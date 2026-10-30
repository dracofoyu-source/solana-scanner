"""Helius miss check: how many real 10x runners does the candidate rule never look at?

The tracker only grades candidates (grader.is_candidate: graduated, trades downloaded at 10 min, or seen doubling).
This check grades the OTHER coins (~24,600 a day on 17-19 Oct) once they are 25.5 h old, from their own trades:
Helius getTransactionsForAddress(mint) returns every succeeded transaction naming the coin, pump.fun's TradeEvent is
read from each one's logs (tradefeed's decoder: only lines logged by the pump.fun program itself), the trades become
1-minute candles up to hour 15 and 5-minute candles after it -- the candles a normal grade gets from pump.fun -- and
grader.grade judges them with the tracker's own rule. Probe 20 Oct: 149/149 of a busy coin's first-10-minute trades
equal pump.fun's own list; a 3,922-trade runner got the tracker's exact grade at all 6 moments.

Which coins: those whose mint hash falls in MISS_SHARE (1.0 = every coin), a fixed, random-like choice a restart can't
change; oldest first, from MISS_FROM. Results go to the check's OWN database (data/v1/misscheck.db); tracker.db is only
ever opened read-only. A coin whose curve completed (the tracker's feed missed the graduation), one whose curve
trades in another currency (USDC: pump.fun's TradeEvent then has 0 SOL), a token that isn't a pump.fun coin, or one
too busy for MISS_MAX_PAGES is noted, not graded.

Credits: Helius meters this call at 10 per 100 returned transactions (10 at least; a failed answer is free). This
month's (UTC) credits are counted in misscheck.db with each result, and the check makes no calls once
MISS_CREDIT_BUDGET is reached. The key is read from secrets/helius_key.txt and never printed: every error is scrubbed.

    python -m tracker.misscheck run            keep checking (the server's candle-misscheck service)
    python -m tracker.misscheck report         what it found so far, in plain words (no Helius calls)
    python -m tracker.misscheck validate --n 40   grade coins the tracker graded too, and compare (spends credits)
"""
import argparse
import base64
import collections
import hashlib
import json
import math
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from tracker.config import (DB_PATH, GRADE1M_AGE_H, HELIUS_KEY_FILE, HELIUS_RPC, MISS_CREDIT_BUDGET, MISS_DB,
                            MISS_FROM, MISS_GAP_S, MISS_MAX_PAGES, MISS_MIN_AGE_H, MISS_ON, MISS_POLL_S, MISS_SHARE,
                            MISS_STOP_ON_SHORT_PAGE, MOMENTS_MIN)
from tracker.grader import grade
from tracker.tradefeed import DONE, INVOKE, PUMP, _err, _quiet_libraries, b58, log, read_key, scrub, trades_in_logs

ROOT = Path(__file__).resolve().parents[1]
LIMIT = 1000                      # transactions per page (Helius's most)
MAX_ATTEMPTS = 5                  # a coin whose fetch failed this often is given up ("failed")
RETRY_S = 600                     # a failed coin is tried again 10 minutes later
BATCH = 50                        # coins per step (then the loop checks the clock, the STOP file and the budget)
PAUSE_429_S = 60                  # Helius said "too many requests": no calls for a minute
BEFORE_S = 60                     # the trades window opens a minute before the launch the feed reported
COMPLETE_EVENT = hashlib.sha256(b"event:CompleteEvent").digest()[:8]   # pump.fun: the bonding curve is full
STATUS_EVERY_S = 600
FINAL = ("graded", "no_trades", "not_pump", "not_sol", "too_busy", "graduated", "failed")
UP95_ZERO = 2.996                 # 95% one-sided upper limit of a Poisson count when none was seen

SCHEMA = """
CREATE TABLE IF NOT EXISTS checks(
  mint TEXT PRIMARY KEY, created REAL, checked REAL, status TEXT, attempts INTEGER DEFAULT 0, next_try REAL,
  txs INTEGER, trades INTEGER, pages INTEGER, credits INTEGER, short_then_more INTEGER DEFAULT 0, odd INTEGER,
  runner INTEGER, peak_x REAL, note TEXT);
CREATE INDEX IF NOT EXISTS checks_created ON checks(created);
CREATE TABLE IF NOT EXISTS grades(
  mint TEXT, moment INTEGER, alertable INTEGER, entry REAL, peak REAL, runner INTEGER, mins_to_10x REAL, dip REAL,
  p24 REAL, coarse INTEGER, PRIMARY KEY(mint, moment));
CREATE TABLE IF NOT EXISTS runner_trades(mint TEXT PRIMARY KEY, trades TEXT);
CREATE TABLE IF NOT EXISTS usage(month TEXT PRIMARY KEY, credits INTEGER DEFAULT 0, calls INTEGER DEFAULT 0);
"""
GRADE_FIELDS = ("alertable", "entry", "peak", "runner", "mins_to_10x", "dip", "p24", "coarse")


def month_of(now):
    return datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m")


def day_of(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")


def in_sample(mint, share):
    """A fixed, random-like yes/no per coin: its hash below `share`. A bigger share keeps every coin a smaller one had."""
    return int.from_bytes(hashlib.sha256(mint.encode()).digest()[:8], "big") / 2 ** 64 < share


# ---------------------------------------------------------------- Helius
def fetch(post, url, mint, t0, t1, max_pages, stop_on_short, sleep, gap_s):
    """Every succeeded transaction naming `mint` with block time in [t0, t1], oldest first, page by page.
    Credits as Helius meters them; a page cap reached = not complete. A first FULL page without a single pump.fun
    trade of this coin = not a pump.fun coin (an old token the feed reported as new): stop there."""
    out = {"txs": [], "pages": 0, "calls": 0, "credits": 0, "complete": False, "short_then_more": False,
           "not_pump": False, "error": None, "status_code": None}
    token, short = None, False
    while out["pages"] < max_pages:
        if out["calls"] and gap_s:
            sleep(gap_s)
        opts = {"transactionDetails": "full", "sortOrder": "asc", "limit": LIMIT, "encoding": "json",
                "maxSupportedTransactionVersion": 1,     # 20 Oct: Helius refuses 0 (there are version-1 transactions)
                "filters": {"status": "succeeded", "blockTime": {"gte": int(t0), "lte": int(t1)}}}
        if token:
            opts["paginationToken"] = token
        out["calls"] += 1
        try:
            r = post(url, json={"jsonrpc": "2.0", "id": 1, "method": "getTransactionsForAddress",
                                "params": [mint, opts]}, timeout=60)
            body = r.json() if r.status_code == 200 else None
        except Exception as e:  # noqa: BLE001 -- the network, a timeout, an answer that isn't JSON
            out["error"] = _err(e, None)
            return out
        if r.status_code != 200 or not isinstance(body, dict) or not isinstance(body.get("result"), dict):
            out["status_code"] = r.status_code
            err = body.get("error") if isinstance(body, dict) else None
            out["error"] = f"HTTP {r.status_code} {scrub(json.dumps(err) if err else '', None)[:200]}".strip()
            return out
        data = body["result"].get("data") or []
        out["pages"] += 1
        out["credits"] += max(10, math.ceil(len(data) / 100) * 10)
        if short and data:
            out["short_then_more"] = True
        out["txs"] += data
        if out["pages"] == 1 and len(data) >= LIMIT and not decode(data, mint)[0]:
            out["not_pump"] = True
            return out
        token = body["result"].get("paginationToken")
        if not token:
            out["complete"] = True
            return out
        if len(data) < LIMIT:
            short = True
            if stop_on_short:
                out["complete"] = True
                return out
    return out


def _pump_data(logs):
    """The raw bytes of every "Program data:" line logged while the pump.fun program is on top of the call stack."""
    stack = []
    for line in logs or ():
        if not isinstance(line, str):
            continue
        if line.startswith("Program data: "):
            if stack and stack[-1] == PUMP:
                try:
                    yield base64.b64decode(line[14:], validate=True)
                except ValueError:
                    pass
            continue
        m = INVOKE.match(line)
        if m:
            stack.append(m.group(1))
        elif DONE.match(line) and stack:
            stack.pop()


def _completes(logs, mint):
    """pump.fun's CompleteEvent (user, mint, bonding curve, time) for this coin: its curve filled up = it graduated."""
    for raw in _pump_data(logs):
        if raw[:8] == COMPLETE_EVENT and mint in {b58(raw[o:o + 32]) for o in (8, 40, 72) if len(raw) >= o + 32}:
            return True
    return False


def decode(txs, mint):
    """(this coin's pump.fun trades oldest first, did its curve complete?, undecodable trade lines)."""
    trades, graduated, odd = [], False, 0
    for t in txs:
        logs = ((t or {}).get("meta") or {}).get("logMessages") or []
        got, bad, _ = trades_in_logs(logs)
        odd += bad
        trades += [x for x in got if x["mint"] == mint]
        graduated = graduated or _completes(logs, mint)
    trades.sort(key=lambda x: x["ts"])                 # stable: same-second trades keep Helius's (block) order
    return trades, graduated, odd


def _bucket(trades, size):
    out = {}
    for t in trades:
        k, p = int(t["ts"]) // size * size, t["price_sol"]
        if k not in out:
            out[k] = [k, p, p, p, p]
        else:
            c = out[k]
            c[2], c[3], c[4] = max(c[2], p), min(c[3], p), p
    return [tuple(v) for _, v in sorted(out.items())]


def candles(trades, created):
    """The candles a normal grade gets from pump.fun: 1-minute ones fetched at hour 15 (so they end there) and
    5-minute ones for the whole day (the grade uses them only after the 1-minute ones end)."""
    cut = created + GRADE1M_AGE_H * 3600
    return _bucket([t for t in trades if t["ts"] < cut], 60), _bucket(trades, 300)


def check_coin(post, url, mint, created, max_pages, stop_on_short, sleep, gap_s):
    f = fetch(post, url, mint, created - BEFORE_S, created + MISS_MIN_AGE_H * 3600, max_pages, stop_on_short, sleep,
              gap_s)
    out = {"txs": len(f["txs"]), "pages": f["pages"], "calls": f["calls"], "credits": f["credits"],
           "short_then_more": int(f["short_then_more"])}
    if f["error"]:
        return {**out, "status": "error", "note": f["error"], "status_code": f["status_code"]}
    if f["not_pump"]:
        return {**out, "status": "not_pump", "note": "a full first page without one pump.fun trade of this coin"}
    trades, graduated, odd = decode(f["txs"], mint)
    out.update(trades=len(trades), odd=odd)
    if not f["complete"]:
        best = max((t["price_sol"] for t in trades), default=0)
        first = trades[0]["price_sol"] if trades else 0
        note = f"first {len(trades)} trades: best price {best / first:.1f}x the first" if first else None
        return {**out, "status": "too_busy", "note": note}
    if graduated:
        return {**out, "status": "graduated", "note": "its curve completed, but the tracker has no graduation"}
    if not trades:
        return {**out, "status": "no_trades"}
    priced = [t for t in trades if t["price_sol"] > 0]
    if not priced:                                     # 20 Oct, DywZVK..: a USDC curve -> 0 SOL in every TradeEvent
        return {**out, "status": "not_sol", "note": "trades in another currency (e.g. USDC): price unknown"}
    trades = priced
    c1m, c5m = candles(trades, created)
    grades = {}
    for m in MOMENTS_MIN:
        g = grade(m, created, c1m, c5m)
        if g:
            grades[m] = g
    runner = int(any(g["runner"] for g in grades.values()))
    peak_x = max((g["peak"] / g["entry"] for g in grades.values() if g["entry"]), default=None)
    return {**out, "status": "graded", "grades": grades, "runner": runner, "peak_x": peak_x,
            "trades_list": trades if runner else None}


# ---------------------------------------------------------------- the check's own database
class MissDB:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, isolation_level=None, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)

    def row(self, mint):
        r = self.db.execute("SELECT * FROM checks WHERE mint=?", (mint,)).fetchone()
        return dict(r) if r else None

    def grades(self, mint):
        return {r["moment"]: dict(r) for r in self.db.execute("SELECT * FROM grades WHERE mint=?", (mint,))}

    def runner_trades(self, mint):
        r = self.db.execute("SELECT trades FROM runner_trades WHERE mint=?", (mint,)).fetchone()
        return json.loads(r[0]) if r else None

    def skip(self, now):
        """Coins not to check now: done for good, or failed and waiting for their retry time."""
        return {r[0] for r in self.db.execute(
            f"SELECT mint FROM checks WHERE status IN ({','.join('?' * len(FINAL))}) OR next_try > ?", (*FINAL, now))}

    def month_credits(self, now):
        r = self.db.execute("SELECT credits FROM usage WHERE month=?", (month_of(now),)).fetchone()
        return r[0] if r else 0

    def _add_credits(self, now, credits, calls):
        self.db.execute("INSERT INTO usage(month, credits, calls) VALUES(?,?,?) ON CONFLICT(month) DO UPDATE SET "
                        "credits=credits+excluded.credits, calls=calls+excluded.calls", (month_of(now), credits, calls))

    def add_credits(self, now, credits, calls):
        self._add_credits(now, int(credits), int(calls))

    def save(self, mint, created, now, r):
        """One coin's result and the credits it cost, in one transaction (a crash can't lose either alone)."""
        prev = self.row(mint)
        attempts = (prev["attempts"] if prev else 0) + 1
        status, next_try = r["status"], None
        if status == "error":
            if attempts >= MAX_ATTEMPTS:
                status = "failed"
            else:
                next_try = now + RETRY_S
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.db.execute(
                "INSERT OR REPLACE INTO checks(mint, created, checked, status, attempts, next_try, txs, trades, pages, "
                "credits, short_then_more, odd, runner, peak_x, note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mint, created, now, status, attempts, next_try, r.get("txs"), r.get("trades"), r.get("pages"),
                 (prev["credits"] or 0 if prev else 0) + int(r.get("credits") or 0), int(r.get("short_then_more") or 0),
                 r.get("odd"), r.get("runner"), r.get("peak_x"), r.get("note")))
            self.db.execute("DELETE FROM grades WHERE mint=?", (mint,))
            for m, g in (r.get("grades") or {}).items():
                self.db.execute(f"INSERT INTO grades(mint, moment, {','.join(GRADE_FIELDS)}) VALUES(?,?,"
                                f"{','.join('?' * len(GRADE_FIELDS))})", (mint, m, *[g.get(k) for k in GRADE_FIELDS]))
            if r.get("trades_list"):
                self.db.execute("INSERT OR REPLACE INTO runner_trades(mint, trades) VALUES(?,?)",
                                (mint, json.dumps(r["trades_list"])))
            self._add_credits(now, int(r.get("credits") or 0), int(r.get("calls") or r.get("pages") or 0))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise


def _ro(path):
    db = sqlite3.connect("file:" + quote(Path(path).as_posix(), safe="/:") + "?mode=ro", uri=True, timeout=30)
    db.row_factory = sqlite3.Row
    return db


# coins only the second feed (PumpDev) sent are left out: the Helius credits go on the same coins as before it
UNWATCHED = ("FROM coins WHERE created >= ? AND created <= ? AND migrated IS NULL AND COALESCE(trades_saved,0)=0 "
             "AND COALESCE(x2_seen,0)=0 AND COALESCE(instant,0)=0 AND COALESCE(source,'live') != 'pumpdev'")


# ---------------------------------------------------------------- the loop
class Checker:
    def __init__(self, key, post, tracker_db, miss_db, clock=time.time, sleep=time.sleep, log=log, share=MISS_SHARE,
                 budget=MISS_CREDIT_BUDGET, start=MISS_FROM, gap_s=MISS_GAP_S, stop_on_short=MISS_STOP_ON_SHORT_PAGE,
                 max_pages=MISS_MAX_PAGES, batch=BATCH):
        self.key, self.post = key, post
        self.url = HELIUS_RPC.format(key=key)
        self.tracker = _ro(tracker_db)
        self.db = MissDB(miss_db)
        self.clock, self.sleep, self.log = clock, sleep, log
        self.share, self.budget, self.start, self.gap_s = share, budget, start, gap_s
        self.stop_on_short, self.max_pages, self.batch = stop_on_short, max_pages, batch
        self.pause_until, self.said_budget = 0.0, None
        self.stats = collections.Counter()

    def pool(self, now):
        """Never-graded coins in the sample, old enough, not done (or waiting for a retry), oldest first."""
        rows = self.tracker.execute(f"SELECT mint, created {UNWATCHED} ORDER BY created",
                                    (self.start, now - MISS_MIN_AGE_H * 3600)).fetchall()
        skip = self.db.skip(now)
        return [(m, c) for m, c in rows if m not in skip and in_sample(m, self.share)]

    def _over_budget(self, now):
        used = self.db.month_credits(now)
        if used < self.budget:
            return False
        if self.said_budget != month_of(now):
            self.log(f"misscheck: this month's credits ({used:,}) reached the budget ({self.budget:,}): "
                     f"no Helius calls until next month")
            self.said_budget = month_of(now)
        return True

    def step(self, now):
        """Check up to `batch` coins. Returns how many were checked."""
        if now < self.pause_until or self._over_budget(now):
            return 0
        n = 0
        for mint, created in self.pool(now)[:self.batch]:
            if self._over_budget(now):
                break
            if n and self.gap_s:
                self.sleep(self.gap_s)
            r = check_coin(self.post, self.url, mint, created, self.max_pages, self.stop_on_short, self.sleep,
                           self.gap_s)
            if r["status"] == "error":
                r["note"] = scrub(r.get("note"), self.key)
                self.log(f"misscheck: {mint} error: {r['note']}")
                if r.get("status_code") == 429:
                    self.pause_until = now + PAUSE_429_S
            self.db.save(mint, created, now, r)
            self.stats[r["status"]] += 1
            n += 1
            if r.get("runner"):
                self.log(f"misscheck: MISSED RUNNER {mint} (best held {r['peak_x']:.1f}x)")
            if self.pause_until > now:
                break
        return n

    def status_line(self, now):
        by = dict(self.db.db.execute("SELECT status, COUNT(*) FROM checks GROUP BY status").fetchall())
        found = self.db.db.execute("SELECT COUNT(*) FROM checks WHERE status='graded' AND runner=1").fetchone()[0]
        return (f"misscheck status: checked {sum(by.values()):,} {by}, missed runners found {found}, "
                f"credits this month {self.db.month_credits(now):,} of {self.budget:,}, waiting {len(self.pool(now)):,}"
                f", share {self.share:g}")

    def run(self, stop_file=None, until=None):
        last = 0.0
        while True:
            now = self.clock()
            if until is not None and now >= until:
                return "time is up"
            if stop_file is not None and Path(stop_file).exists():
                return "STOP file"
            n = self.step(now)
            if now - last >= STATUS_EVERY_S:
                self.log(self.status_line(now))
                last = now
            if n == 0:
                self.sleep(MISS_POLL_S if now >= self.pause_until else max(1.0, self.pause_until - now))


# ---------------------------------------------------------------- the report
def report(db, tracker, now, share=MISS_SHARE, start=MISS_FROM):
    """Plain words, per launch day (UTC): never-graded coins, how many were checked, the runners found among them, and
    the tracker's own runners the same day -- plus an estimate of how many it misses a day."""
    days = collections.defaultdict(collections.Counter)
    for m, c in tracker.execute(f"SELECT mint, created {UNWATCHED}", (start, now - MISS_MIN_AGE_H * 3600)):
        days[day_of(c)]["unwatched"] += 1
        days[day_of(c)]["sampled"] += in_sample(m, share)
    for r in tracker.execute("SELECT DISTINCT g.mint, c.created FROM grades g JOIN coins c USING(mint) "
                             "WHERE g.runner=1 AND g.audit=0 AND c.created >= ?", (start,)):
        days[day_of(r[1])]["own"] += 1
    found = []
    for r in db.db.execute("SELECT * FROM checks WHERE created >= ?", (start,)):
        d = days[day_of(r["created"])]
        if r["status"] in FINAL:
            d["checked"] += 1
            d[r["status"]] += 1
        if r["status"] in ("graded", "no_trades"):
            d["judged"] += 1
        if r["status"] == "graded" and r["runner"]:
            d["found"] += 1
            found.append(r)
        d["credits"] += r["credits"] or 0
        d["short_then_more"] += r["short_then_more"] or 0
    lines = [f"Miss check (Helius) -- coins the tracker never grades, checked from their own trades. Share checked: "
             f"{share:g}. A day is a launch day (UTC); only coins at least {MISS_MIN_AGE_H:g} h old count."]
    tot = collections.Counter()
    for day in sorted(days):
        d = days[day]
        tot.update(d)
        lines.append(_day_line(day, d))
    lines.append(_day_line("all days", tot))
    used = db.month_credits(now)
    paid = db.db.execute("SELECT COUNT(*), SUM(credits) FROM checks WHERE status IN ('graded','no_trades')").fetchone()
    per = (paid[1] or 0) / paid[0] if paid[0] else 0
    lines.append(f"credits: {used:,} this month; {per:.1f} a judged coin on average; short pages followed by more: "
                 f"{tot['short_then_more']}")
    for r in found[:20]:
        g = db.grades(r["mint"])
        moments = ",".join(str(m) for m, x in sorted(g.items()) if x["runner"])
        lines.append(f"  missed runner {r['mint']} (launch {day_of(r['created'])}, best held {r['peak_x'] or 0:.1f}x,"
                     f" runner at minute {moments})")
    return "\n".join(lines)


def _day_line(day, d):
    judged, found, own, unwatched = d["judged"], d["found"], d["own"], d["unwatched"]
    text = (f"{day}: never-graded coins {unwatched:,}, in the sample {d['sampled']:,}, checked {d['checked']:,} "
            f"(graded {d['graded']:,}, no trades {d['no_trades']:,}, too busy {d['too_busy']}, graduated unseen "
            f"{d['graduated']}, in another currency {d['not_sol']}, not pump.fun {d['not_pump']}, "
            f"failed {d['failed']}); missed runners found {found}; tracker's own runners {own}")
    if judged:
        est = found * unwatched / judged
        if found:
            text += f"; estimate ~{est:,.1f} missed ({est / (est + own):.0%} of all runners)" if est + own else ""
        else:
            up = UP95_ZERO * unwatched / judged
            text += f"; none found: at most ~{up:,.1f} missed (95%)" + (f", {up / (up + own):.0%} of all" if own else "")
    return text


# ---------------------------------------------------------------- comparing with the tracker's own grades
def validate(checker, n, now, log=log):
    """Grade n coins the tracker graded itself (never graduated, so every trade was on the curve; about a quarter of
    them runners) and compare runner yes/no at every moment. Spends credits; saves nothing but the credits."""
    rows = checker.tracker.execute(
        "SELECT c.mint, c.created, MAX(g.runner) r FROM coins c JOIN grades g USING(mint) WHERE c.created >= ? AND "
        "c.created <= ? AND c.migrated IS NULL AND COALESCE(c.instant,0)=0 AND c.graded=1 AND g.audit=0 "
        "GROUP BY c.mint", (checker.start, now - MISS_MIN_AGE_H * 3600)).fetchall()
    order = sorted(rows, key=lambda r: hashlib.sha256(r[0].encode()).digest())
    k = max(1, n // 4)
    pick = [r for r in order if r[2]][:k] + [r for r in order if not r[2]][:n - k]
    pick += [r for r in order if r not in pick][:n - len(pick)]          # one group too small: fill from the other
    same = diff = 0
    lines = []
    for r in pick:
        if checker._over_budget(now):
            break
        res = check_coin(checker.post, checker.url, r[0], r[1], checker.max_pages, checker.stop_on_short,
                         checker.sleep, checker.gap_s)
        checker.db.add_credits(now, res.get("credits") or 0, res.get("calls") or 0)
        if res["status"] != "graded":
            lines.append(f"  {r[0]}: {res['status']} {scrub(res.get('note'), checker.key)}")
            continue
        own = {g["moment"]: g["runner"] for g in checker.tracker.execute(
            "SELECT moment, runner FROM grades WHERE mint=? AND audit=0", (r[0],))}
        for m, mine in own.items():
            new = res["grades"].get(m, {}).get("runner")
            if new == mine:
                same += 1
            else:
                diff += 1
                lines.append(f"  {r[0]} minute {m}: tracker {mine}, Helius {new}")
        checker.sleep(checker.gap_s)
    total = same + diff
    log(f"validate: {len(pick)} coins, {total} grades compared: {same} the same ({same / total:.1%})" if total
        else "validate: nothing compared")
    for line in lines:
        log(line)
    return same, diff


# ---------------------------------------------------------------- command line
class _OneAtATime:
    """Only one checker per data folder (two would pay twice). The lock goes with the process (Linux)."""
    def __init__(self, path):
        self.f = open(path, "a+")
        try:
            import fcntl
        except ImportError:                             # Windows (tests, a laptop run): no lock
            return
        fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m tracker.misscheck",
                                 description="Helius miss check: runners among the coins the tracker never grades.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="keep checking (spends Helius credits, up to MISS_CREDIT_BUDGET a month)")
    sub.add_parser("report", help="what it found so far (no Helius calls)")
    v = sub.add_parser("validate", help="grade coins the tracker graded too and compare (spends credits)")
    v.add_argument("--n", type=int, default=40)
    a = ap.parse_args(argv)
    if a.cmd == "report":
        print(report(MissDB(MISS_DB), _ro(DB_PATH), time.time()))
        return 0
    if (ROOT / "MOVED_TO_SERVER").exists():
        print("The miss check runs on the server (MOVED_TO_SERVER is in this folder): not started here.")
        return 2
    if a.cmd == "run" and not MISS_ON:
        print("The miss check is switched off (MISS_ON = False in tracker/config.py).")
        return 2
    key = read_key(HELIUS_KEY_FILE)
    if key is None:
        print("No usable Helius key in secrets/helius_key.txt (put the key, or the whole URL with api-key=, there).")
        return 2
    _quiet_libraries()
    import requests
    try:
        lock = _OneAtATime(MISS_DB.with_suffix(".lock"))  # noqa: F841 -- held for the life of the process
    except OSError:
        print("Another miss check is already running on this data folder: not started.")
        return 2
    c = Checker(key, requests.post, DB_PATH, MISS_DB)
    try:
        if a.cmd == "validate":
            same, diff = validate(c, a.n, time.time())
            return 0 if same + diff else 1
        log(f"misscheck started: share {c.share:g}, budget {c.budget:,} credits a month, from {day_of(c.start)}")
        why = c.run(stop_file=MISS_DB.parent / "MISS_STOP")
        log(f"misscheck stopped: {why}")
        return 0
    except KeyboardInterrupt:
        log("misscheck stopped: Ctrl+C")
        return 0
    except Exception as e:  # noqa: BLE001 -- never show a traceback that could hold the URL
        log(f"misscheck stopped: {_err(e, key)}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
