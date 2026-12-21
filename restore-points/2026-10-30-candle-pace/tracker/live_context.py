"""Stage 3: what the live tracker knew before each coin launched -- the same facts the lab's dataset gives the coin.

Two unchanged `context.Context` objects and a little bookkeeping (design: the stage-3 plan, step 2):
- `k` answers the per-creator / per-name counts. Launches go in at once (dataset.feed_launch), graduations when they
  happen, runners' creators at their grade time. Its answers are time-filtered, so a coin can be asked about at any
  later moment; an old token (an established coin the launch feed reported as new) is taken back out as soon as a
  snapshot or download shows it is old.
- `w` holds downloaded trades (dataset.feed_trades, after the old check) and is advanced in launch order as coins
  arrive: each young coin keeps a frozen copy of the bot wallets at its launch.
- Proven wallets are kept as wallet -> when it became proven (dataset.feed_runner's own early-buyer rule); a row asks
  only about the coin's own traders.
Rows are dataset.row_for's, scored at 2 and 5 min and at 10 min once the 10-minute download has landed or its
checkpoint was settled (a fallback time covers a missed signal). Nothing here trades, calls the network or writes
anything except its cache file.
"""
import bisect
import collections
import hashlib
import json
import math
import os
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from tracker.config import (GRADE_GIVE_UP_H, INSTANT_SOL, PUMP_PER_MIN, SNAPSHOT_AGES_MIN, TRADE_AGES_MIN,
                            TRADE_DEADLINE_S, TRADE_DELAY_S, TRADE_MAX_PAGES_FIRST)
from tracker.context import BOT_WINDOW_S, Context, norm
from tracker.dataset import (COIN_COLS, EARLY_BUYER_S, NO_WALLET_ID, _files, _read, _ro, _slim, busy_by, coin_basis,
                             counts_as_graduation, creator_wallet_id, feed_launch, feed_runner, feed_trades, is_old,
                             is_runner, load_trades, row_for)
from tracker.features import CTX_KEYS, LAB_MOMENTS, _best_pair

COIN_FIELDS = tuple(s.strip() for s in COIN_COLS.split(","))     # the coin columns the lab reads
KEEP_FIELDS = ("mint", "created", "creator", "name", "symbol", "instant", "migrated")   # older coins: just these
TEN = TRADE_AGES_MIN[0]
# The 10-minute row waits for its download (or the tracker settling the checkpoint). Fallback: the checkpoint deadline
# plus one full grab still in flight (the queue checks the deadline when it starts a job, not when the job ends).
TEN_FALLBACK_S = 60 * TEN + TRADE_DELAY_S + TRADE_DEADLINE_S[TEN] + TRADE_MAX_PAGES_FIRST * 60 / PUMP_PER_MIN + 60
SCORE_GRACE_S = 2                  # a row is scored this long after T at the earliest...
SNAP_WAIT_S = 120                  # ...once every snapshot due before T is done (a snapshot is stamped before its HTTP
                                   # call, so one stamped by T can land after it); past this the row is "incomplete"
BOT_GRACE_S = 30                   # a download fetched before a launch can be handed over a little after it
SEEN_DOWNLOADS_KEEP_S = 3 * 3600   # a download heard twice (files + queue, around a start) is applied once
NAMES_KEEP_S = 7 * 3600            # Context.at() looks 6 h back for same-name coins
COINS_KEEP_S = 4 * 86400           # graduations / grades of older coins still find their creator in the database
TRADES_BACK_S = 2 * BOT_WINDOW_S   # at a rebuild, downloads this far back fill the bot-wallet window
CACHE_VERSION = 2
INF = math.inf
_DATASET_PY = Path(__file__).with_name("dataset.py")


def _day(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")


def _next_day(d):
    return (datetime.strptime(d, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")


def wallet_lookup(db_path):
    """wallet address -> saved id or None, through its own read-only connection (never loads the whole table). Safe to
    call from any thread."""
    db = sqlite3.connect("file:" + quote(Path(db_path).as_posix(), safe="/:") + "?mode=ro", uri=True, timeout=5,
                         check_same_thread=False)
    lock = threading.Lock()

    def lookup(addr):
        with lock:
            r = db.execute("SELECT id FROM wallets WHERE addr=?", (addr,)).fetchone()
        return r[0] if r else None
    return lookup


def _cache_key():
    """The cache is only valid for the dataset rules it was computed with (is_old, the early-buyer window)."""
    code = _DATASET_PY.read_bytes().replace(b"\r\n", b"\n")
    return f"{CACHE_VERSION}:{hashlib.sha256(code).hexdigest()[:16]}"


def _days_between(a, b):
    """Day names from a to b inclusive (YYYY-MM-DD strings)."""
    d, end, out = datetime.strptime(a, "%Y-%m-%d"), datetime.strptime(b, "%Y-%m-%d"), []
    while d <= end:
        out.append(d.strftime("%Y-%m-%d"))
        d += timedelta(days=1)
    return out


class _Tap:
    """Stands in for a Context so feed_runner's own rule says which wallets it would prove, and from when."""
    def __init__(self):
        self.got = None

    def add_runner(self, created, wallets, creator=None, visible_at=None):
        self.got = (created, frozenset(wallets), creator, visible_at)


class Young:
    """A coin still waiting for one of its rows."""
    __slots__ = ("coin", "bots", "snaps", "snap_ts", "best", "trades", "fetches", "settled10", "scored", "dex_done")

    def __init__(self, coin, bots=None):
        self.coin, self.bots = coin, bots                     # bots: frozen BOT_GRACE_S after the launch
        self.snaps, self.snap_ts = [], set()
        self.best = collections.defaultdict(list)            # same de-duplication as dataset.load_trades
        self.trades, self.fetches = [], []
        self.settled10 = False
        self.scored = set()
        self.dex_done = set()                                # snapshot ages whose checkpoint is finished


def _age(a):
    """Checkpoint ages come back from SQLite as floats (10.0): compare them as numbers of minutes."""
    try:
        return int(a) if float(a).is_integer() else float(a)
    except (TypeError, ValueError):
        return a


def reference(y, t_end, row):
    """What the coin looked like at T, for the alert card: the price in SOL (the last trade by T, else the best pair of
    the last snapshot by T), its market cap and the SOL price in dollars."""
    price = None
    trades = [x for x in y.trades if x[0] <= t_end and isinstance(x[5], (int, float)) and x[5] > 0]
    if trades:
        price = float(trades[-1][5])
    else:
        seen = [s for s in y.snaps if s["ts"] <= t_end]
        p = _best_pair(seen[-1]["pairs"]) if seen else None
        try:
            price = float(p.get("pxn")) if p else None
        except (TypeError, ValueError):
            price = None
    return {"price_sol": price, "mc_usd": row.get("mc_usd") if row else None,
            "sol_usd": row.get("meta_sol_usd") if row else None}


class LiveRow:
    """complete = everything the lab's row for this coin and moment would hold had arrived when it was scored (every
    snapshot due before T done; at 10 min, the coin's trade download landed or no download can matter). Only complete
    rows may alert."""
    __slots__ = ("mint", "moment", "due", "scored_at", "row", "known", "created", "ref", "complete")

    def __init__(self, mint, moment, due, scored_at, row, known, created=None, ref=None, complete=True):
        self.mint, self.moment, self.due, self.scored_at, self.row, self.known = mint, moment, due, scored_at, row, known
        self.created, self.ref, self.complete = created, ref or {}, complete

    def __repr__(self):
        return f"LiveRow({self.mint[:6]}.., {self.moment} min, late {self.scored_at - self.due:.0f} s)"


class LiveContext:
    def __init__(self, wallet_id=lambda addr: None):
        """wallet_id(addr) -> the saved wallet id or None (read-only; the tracker's wallets table)."""
        self.k, self.w = Context(), Context()
        self.wallet_id = wallet_id
        self.young = {}                    # mint -> Young
        self.coins = {}                    # mint -> coin dict (kept COINS_KEEP_S for graduations / old tokens)
        self.fed = {}                      # mint -> graduation time fed to k (None = launch only)
        self.old = set()
        self.proven_at = {}                # wallet -> earliest time it counts as proven
        self.runners_fed = {}              # mint -> the grade time it was counted from (one runner per coin)
        self.w_now = -INF
        self.clock = -INF                  # the latest event time seen
        self.pending_bots = collections.deque()               # young coins whose bot wallets aren't frozen yet
        self._bots = frozenset()
        self.seen_downloads = {}           # (mint, fetched, age) -> fetched: each download is applied once
        self.stats = collections.Counter()

    # ---------------------------------------------------------------- events
    def launch(self, coin):
        """A new coin (the feed's create event), in launch order."""
        m = coin["mint"]
        if m in self.coins:
            return
        c = {k: coin.get(k) for k in COIN_FIELDS}
        self.coins[m] = c
        self.young[m] = Young(c)
        self.pending_bots.append(self.young[m])
        if m not in self.old:
            feed_launch(self.k, c)
            self.fed[m] = c["migrated"] if counts_as_graduation(c) else None
        self.stats["launches"] += 1
        self._tick(c["created"])

    def migrate(self, mint, ts, instant, coin=None):
        """A graduation; instant = the coin's instant flag after the store applied its rule (store.mark_migrated).
        coin: the database row, for a coin older than COINS_KEEP_S that is no longer kept here."""
        c = self.coins.get(mint)
        if c is None and coin is not None and mint not in self.old:
            c = {k: coin.get(k) for k in COIN_FIELDS}
            c["migrated"] = None
            self.coins[mint], self.fed[mint] = c, None
        if c is None or c.get("migrated") is not None:
            return
        c["migrated"], c["instant"] = ts, instant
        if mint in self.fed and self.fed[mint] is None and counts_as_graduation(c):
            self.k.add_graduation(c.get("creator"), ts)
            self.fed[mint] = ts

    def snapshot(self, row):
        y = self.young.get(row.get("mint"))
        if y is None:
            return
        if row.get("age") is not None:
            y.dex_done.add(_age(row["age"]))                  # the tracker saves a snapshot before it finishes its job
        if row.get("ts") is None or row["ts"] in y.snap_ts:
            return
        y.snap_ts.add(row["ts"])
        bisect.insort(y.snaps, {"ts": row["ts"], "pairs": [_slim(p) for p in row.get("pairs") or [] if isinstance(p, dict)]},
                      key=lambda s: s["ts"])
        self._check_old(y)
        self._tick(row["ts"])

    def download(self, row):
        """A saved trade download (store.append("trades", ...)): its record and its new trades."""
        m = row.get("mint")
        rec = (row.get("fetched") or 0, bool(row.get("complete")), row.get("age"), row.get("why"))
        key = (m, rec[0], _age(rec[2]))
        if key in self.seen_downloads:                        # read from the files AND heard live around a start
            self.stats["downloads_twice"] += 1
            return
        self.seen_downloads[key] = rec[0]
        new = [tuple(x) for x in row.get("new") or []]
        y = self.young.get(m)
        if y is not None:
            copies = collections.defaultdict(list)
            for x in new:
                copies[(x[0], x[1], x[2], x[3], x[4])].append(x)
            for key, lst in copies.items():
                if len(lst) > len(y.best[key]):
                    y.best[key] = lst
            y.trades = sorted((x for lst in y.best.values() for x in lst), key=lambda x: (x[0], x[7] or 0))
            bisect.insort(y.fetches, rec)
            if _age(row.get("age")) == TEN:
                y.settled10 = True
            self._check_old(y)
        elif m in self.coins and m not in self.old and new and is_old(self.coins[m], sorted(new), None):
            self.mark_old(m)                                  # a late grab that shows an old token
        if m not in self.old:                                 # an old token's trades never reach the context
            feed_trades(self.w, self.coins.get(m) or {"mint": m}, new, [rec[0]] * len(new))
        self._tick(rec[0])

    def settled(self, mint, age):
        """The tracker finished a coin's trade checkpoint without a download (not busy, or dropped)."""
        y = self.young.get(mint)
        if y is not None and _age(age) == TEN:
            y.settled10 = True

    def dex_settled(self, mint, age, state):
        """The tracker finished a coin's snapshot checkpoint (done, skipped or dropped)."""
        y = self.young.get(mint)
        if y is not None and state in (2, 3, 4):
            y.dex_done.add(_age(age))

    def runner(self, mint, grade_time, trades, coin=None):
        """A runner's 24 h grade was written at grade_time: its early buyers become proven, its creator gets a runner."""
        c = dict(coin or self.coins.get(mint) or {})
        if not c:
            return False
        c["creator_wallet"] = creator_wallet_id(c.get("creator"), self.wallet_id)
        tap = _Tap()
        if not feed_runner(tap, c, trades, grade_time):
            return False
        created, wallets, creator, visible = tap.got
        before = self.runners_fed.get(mint)
        if before is not None:
            if visible >= before:
                return False                                  # already counted, from an earlier grade time
            lst = self.k.runners.get(creator, [])             # counted later before: move it to the earlier time
            i = bisect.bisect_left(lst, before)
            if i < len(lst) and lst[i] == before:
                del lst[i]
        self.runners_fed[mint] = visible
        self.k.add_runner(created, (), creator, visible_at=visible)
        for w in wallets:
            if visible < self.proven_at.get(w, INF):
                self.proven_at[w] = visible
        self.stats["runners"] += 1
        return True

    # ---------------------------------------------------------------- rows
    @staticmethod
    def snaps_in(y, moment):
        """Every snapshot that could be stamped by T is in: the checkpoints of all ages before the moment are done
        (a snapshot stamped by T belongs to a batch started by T, i.e. to an age due before it)."""
        return all(a in y.dex_done for a in SNAPSHOT_AGES_MIN if a < moment)

    @staticmethod
    def trades_in(y, moment):
        """At 10 min: the download landed or the tracker settled the checkpoint -- or the coin isn't busy by T, so it
        can't have trade clues at T (dataset.trade_gate) and no download can change its row."""
        return moment != TEN or y.settled10 or not busy_by(y.coin, y.snaps, y.coin["created"] + 60 * moment)

    def ready(self, y, moment, now):
        t_end = y.coin["created"] + 60 * moment
        if now < t_end + SCORE_GRACE_S:
            return False
        if not (self.snaps_in(y, moment) or now >= t_end + SNAP_WAIT_S):
            return False
        return self.trades_in(y, moment) or now >= y.coin["created"] + TEN_FALLBACK_S

    def due(self, now):
        """Rows that became ready by now, oldest first; each young coin is dropped once all its rows are out."""
        self._tick(now)
        out = []
        for m, y in list(self.young.items()):
            for moment in LAB_MOMENTS:
                if moment not in y.scored and self.ready(y, moment, now):
                    y.scored.add(moment)
                    row, known = self.row(y, moment)
                    due_at = y.coin["created"] + 60 * moment
                    out.append(LiveRow(m, moment, due_at, now, row, known, y.coin["created"],
                                       reference(y, due_at, row),
                                       complete=self.snaps_in(y, moment) and self.trades_in(y, moment)))
            if len(y.scored) == len(LAB_MOMENTS):
                del self.young[m]
        self.stats["rows"] += sum(r.row is not None for r in out)
        out.sort(key=lambda r: (r.due, r.mint, r.moment))
        return out

    def row(self, y, moment):
        c = y.coin
        if c.get("creator_wallet") in (None, NO_WALLET_ID):  # the creator may have got an id from this coin's download
            c["creator_wallet"] = creator_wallet_id(c.get("creator"), self.wallet_id)
        if y.bots is None:                                    # scored before its grace ended: freeze it now
            self._settle_bots(c["created"])
        k = self.k.at(c)
        traders = {x[1] for x in y.trades}
        known = {key: k[key] for key in CTX_KEYS}
        known["bot_wallets"] = y.bots
        known["proven_wallets"] = {w for w in traders if self.proven_at.get(w, INF) <= c["created"]}
        return row_for(c, y.trades or None, y.snaps, known, moment, coin_basis(c, y.fetches, y.snaps)), known

    # ---------------------------------------------------------------- upkeep
    def prune(self, now):
        """Forget what no future row can need: names older than 6 h (+1 h), coins older than COINS_KEEP_S."""
        for key, lst in list(self.k.names.items()):
            i = bisect.bisect_left(lst, (now - NAMES_KEEP_S,))
            if i:
                del lst[:i]
            if not lst:
                del self.k.names[key]
        old = [m for m, c in self.coins.items() if c["created"] < now - COINS_KEEP_S and m not in self.young]
        for m in old:
            del self.coins[m]
            self.fed.pop(m, None)
        self.seen_downloads = {k: t for k, t in self.seen_downloads.items() if t >= now - SEEN_DOWNLOADS_KEEP_S}

    def _tick(self, t):
        if t is not None and t > self.clock:
            self.clock = t
            self._settle_bots(t - BOT_GRACE_S)

    def _settle_bots(self, upto):
        """Freeze the bot wallets of coins launched by `upto`, in launch order, moving w's window along with them."""
        while self.pending_bots and self.pending_bots[0].coin["created"] <= upto:
            y = self.pending_bots.popleft()
            t = y.coin["created"]
            if t > self.w_now:
                self.w.at({"mint": None, "created": t})      # moves the bot-wallet window to t
                self.w_now = t
            elif t < self.w_now:
                self.stats["bots_out_of_order"] += 1         # launched "earlier" than one already frozen
            bots = frozenset(self.w.bots)
            if bots != self._bots:
                self._bots = bots                             # consecutive coins share one copy while it is unchanged
            y.bots = self._bots

    def _check_old(self, y):
        m = y.coin["mint"]
        if m not in self.old and is_old(y.coin, y.trades, y.snaps):
            self.mark_old(m)

    def mark_old(self, m):
        """An old token: take its launch, names and graduation back out of k; its later trades are never fed."""
        self.old.add(m)
        self.stats["old"] += 1
        c = self.coins.get(m)
        if c is None or m not in self.fed:
            return
        grad = self.fed.pop(m)
        lst = self.k.launches.get(c.get("creator"), [])
        i = bisect.bisect_left(lst, c["created"])
        if i < len(lst) and lst[i] == c["created"]:
            del lst[i]
        for key in {norm(c.get("name")), norm(c.get("symbol"))} - {""}:
            names = self.k.names.get(key, [])
            if (c["created"], m) in names:
                names.remove((c["created"], m))
        if grad is not None:
            g = self.k.grads.get(c.get("creator"), [])
            i = bisect.bisect_left(g, grad)
            if i < len(g) and g[i] == grad:
                del g[i]

    # ---------------------------------------------------------------- start-up
    @classmethod
    def rebuild(cls, data_dir, now, wallet_id=None, cache_path=None, settled=(), settled_dex=None, log=None,
                pace=None):
        """What the tracker knew at `now`, from tracker.db + its day files (nothing after `now` is used). Rows that
        were ready by `now` count as done: after a restart they would be late. settled: young coins whose 10-minute
        trade checkpoint is already finished; settled_dex: {mint: snapshot ages finished} (both from the tracker's
        checkpoints). pace(): called between units of work, so a background rebuild can let other threads run.
        Returns (LiveContext, report).
        Memory stays small: older coins are streamed from the database once, and only their launch counts, last 7 h
        of names and last 4 days of coins are kept."""
        t0 = time.time()
        data_dir = Path(data_dir)
        lc = cls(wallet_id or wallet_lookup(data_dir / "tracker.db"))
        pace = pace or (lambda: None)
        hist = History(data_dir, cache_path or data_dir / "live" / "cache.json", now, pace)
        cache = hist.load()
        done = cache["final_through"]
        fresh_from = 0.0 if done is None else _day_start(_next_day(done))
        young_from = now - TEN_FALLBACK_S - 300
        db = _ro(data_dir / "tracker.db")
        try:
            runners = {r[0] for r in db.execute("SELECT DISTINCT mint FROM grades WHERE runner=1 AND audit=0")}
            sub = {r["mint"]: dict(r) for r in db.execute(          # full rows only where needed: days not cached
                f"SELECT {COIN_COLS} FROM coins WHERE created >= ? AND created <= ?", (fresh_from, now))}
            missing = sorted(runners - set(sub))                     # ...and runners from cached days
            for i in range(0, len(missing), 500):
                chunk = missing[i:i + 500]
                sub.update({r["mint"]: dict(r) for r in db.execute(
                    f"SELECT {COIN_COLS} FROM coins WHERE created <= ? AND mint IN ({','.join('?' * len(chunk))})",
                    (now, *chunk))})
            runners &= set(sub)
            young = sorted((c for c in sub.values() if c["created"] >= young_from), key=lambda c: c["created"])
            since = min([now - TRADES_BACK_S] + [c["created"] for c in young])
            judged = hist.judge(sub, young_from, runners, cache, since, {c["mint"] for c in young})
            lc.old = set(judged["old"])
            n = 0
            for r in db.execute(f"SELECT {','.join(KEEP_FIELDS)} FROM coins WHERE created < ? ORDER BY created",
                                (young_from,)):                       # every earlier launch, in launch order
                n += 1
                pace()
                c = dict(zip(KEEP_FIELDS, r))
                if c["mint"] in lc.old:
                    continue
                if c["migrated"] is not None and c["migrated"] > now:
                    c["migrated"] = None
                feed_launch(lc.k, c if c["created"] >= now - NAMES_KEEP_S else dict(c, name=None, symbol=None))
                if c["created"] >= now - COINS_KEEP_S:
                    lc.coins[c["mint"]] = c
                    lc.fed[c["mint"]] = c["migrated"] if counts_as_graduation(c) else None
        finally:
            db.close()
        for m in sorted(runners):
            t = judged["grade_time"].get(m, sub[m]["created"] + GRADE_GIVE_UP_H * 3600)
            lc.runner(m, t, judged["runner_trades"].get(m), coin=sub[m])
        recent = judged["recent"]
        events = [(c["created"], 0, "launch", c) for c in young]
        events += [(c["migrated"], 2, "migrate", c) for c in young
                   if c.get("migrated") is not None and c["migrated"] <= now]
        events += [(r["ts"], 1, "snapshot", r) for r in recent["snapshots"]]
        events += [(r["fetched"], 1, "download", r) for r in recent["trades"]]
        events.sort(key=lambda e: (e[0], e[1]))
        for _, _, kind, x in events:
            _apply(lc, kind, x)
        for m in settled:
            lc.settled(m, TEN)
        for m, ages in (settled_dex or {}).items():
            for a in ages:
                lc.dex_settled(m, a, 2)
        skipped = lc.due(now)                                 # ready while the tracker was down: too late now
        lc.prune(now)
        report = {"seconds": round(time.time() - t0, 1), "coins": n + len(young), "young": len(lc.young),
                  "old_tokens": len(lc.old), "runners": lc.stats["runners"], "rows_skipped": len(skipped),
                  "files_read": hist.files_read, "cache": hist.cache_note}
        if log:
            log(f"live context rebuilt: {report}")
        return lc, report


def _day_start(d):
    return datetime.strptime(d, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()


def _apply(lc, kind, x, t=None):
    """One saved event into lc, the way the tracker will hand it over live."""
    if kind == "launch":                                      # at launch only the create event's facts are known
        lc.launch(dict(x, migrated=None, instant=1 if (x.get("sol_amount") or 0) >= INSTANT_SOL else 0))
    elif kind == "migrate":
        lc.migrate(x["mint"], x["migrated"], x["instant"], coin=x)
    elif kind == "snapshot":
        lc.snapshot(x)
    elif kind == "download":
        lc.download(x)
    elif kind == "runner":
        coin, trades = x
        lc.runner(coin["mint"], t, trades, coin=coin)


class History:
    """Facts about finished days, cached in cache.json: old tokens (dataset.is_old on all their data), runners'
    first-10-minute trades (an empty list when none were saved) and grade times. A day's coins are final once the day
    after it has ended (no file of theirs can change); later days are read again at every start. The cache is keyed on
    dataset.py, so changed rules never reuse old answers."""

    def __init__(self, data_dir, cache_path, now, pace=None):
        self.dir, self.path, self.now = Path(data_dir), Path(cache_path), now
        self.pace = pace or (lambda: None)
        self.files_read = 0
        self.cache_note = "cache used"

    def load(self):
        try:
            c = json.loads(self.path.read_text(encoding="utf-8"))
            if c.get("key") == _cache_key():
                return c
            self.cache_note = "cache made with other rules: rebuilt"
        except (OSError, ValueError):
            self.cache_note = "no cache yet: built"
        return {"key": _cache_key(), "final_through": None, "old": [], "grade_time": {}, "runner_trades": {}}

    def _save(self, c):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(c, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, self.path)

    def _rows(self, kind, days):
        for p in _files(self.dir, kind, days):
            self.files_read += 1
            for r in _read(p):
                self.pace()
                yield r

    def judge(self, by_mint, young_from, runners, cache, since=None, young_mints=()):
        """{"old": mints, "grade_time": {mint: t}, "runner_trades": {mint: trades}} for coins launched before
        young_from, from data up to now only, plus "recent": the trade downloads fetched in [since, now] and the young
        coins' snapshots (the same pass over the files). by_mint: the coins of days not cached yet, and the runners.
        Finished days come from the cache, extended and saved here."""
        now_day = _day(self.now)
        final = (datetime.strptime(now_day, "%Y-%m-%d") - timedelta(days=2)).strftime("%Y-%m-%d")
        done = cache["final_through"]
        coins = {m: c for m, c in by_mint.items() if c["created"] < young_from}
        todo = {m for m, c in coins.items() if done is None or _day(c["created"]) > done}
        # runners graded after their day was cached still need their first trades (grades come 25.5-80 h later)
        late_runners = {m for m in runners & set(coins) if m not in todo and m not in cache["runner_trades"]}
        want_trades = (runners & todo) | late_runners
        days = {_day(coins[m]["created"]) for m in todo | late_runners}
        days |= {_next_day(d) for d in days}
        if since is not None:
            days |= set(_days_between(_day(since), now_day))
        young_mints = set(young_mints)
        first, pc = {}, {}
        keep = collections.defaultdict(dict)
        recent_t, recent_s = [], []
        for r in self._rows("trades", days):
            m, fetched = r.get("mint"), r.get("fetched") or 0
            if since is not None and since <= fetched <= self.now:
                recent_t.append(r)
            if (m not in todo and m not in late_runners) or fetched > self.now:
                continue
            for x in r.get("new") or []:
                if m not in first or x[0] < first[m]:
                    first[m] = x[0]
            if m in want_trades:
                copies = collections.defaultdict(list)
                for x in r.get("new") or []:
                    if x[0] <= coins[m]["created"] + EARLY_BUYER_S:
                        copies[(x[0], x[1], x[2], x[3], x[4])].append(list(x))
                for key, lst in copies.items():
                    if len(lst) > len(keep[m].get(key, ())):
                        keep[m][key] = lst
        for r in self._rows("snapshots", days):
            m = r.get("mint")
            if r.get("ts") is None or r["ts"] > self.now:
                continue
            if m in young_mints:
                recent_s.append(r)
            if m not in todo:
                continue
            for p in r.get("pairs") or []:
                v = p.get("pc") if isinstance(p, dict) else None
                if isinstance(v, (int, float)) and (m not in pc or v < pc[m]):
                    pc[m] = v
        gtime = dict(cache["grade_time"])
        cdays = None if done is None else set(_days_between(_next_day(done), now_day))
        for r in self._rows("candles", cdays):
            m, t = r.get("mint"), r.get("fetched")
            if r.get("interval") == "5m" and m and isinstance(t, (int, float)) and t <= self.now:
                gtime[m] = min(t, gtime.get(m, t))
        old_new = set()
        for m in todo:
            tr = [(first[m],)] if m in first else None
            sn = [{"pairs": [{"pc": pc[m]}]}] if m in pc else None
            if is_old(coins[m], tr, sn):
                old_new.add(m)
        early = {m: sorted((tuple(x) for lst in keep[m].values() for x in lst), key=lambda x: (x[0], x[7] or 0))
                 for m in want_trades}                         # [] = a runner with no saved trades (cached as such)
        trades = {m: [tuple(x) for x in v] for m, v in cache["runner_trades"].items()}
        trades.update(early)
        out = {"old": set(cache["old"]) | old_new, "grade_time": gtime, "runner_trades": trades,
               "recent": {"trades": recent_t, "snapshots": recent_s}}
        if done is None or final > done:                      # days now finished: remember them
            fin = {m for m in todo if _day(coins[m]["created"]) <= final}
            keep_trades = {m: v for m, v in trades.items() if m in cache["runner_trades"] or m in late_runners
                           or (m in fin and m in runners)}
            self._save({"key": _cache_key(), "final_through": final if done is None else max(final, done),
                        "old": sorted(set(cache["old"]) | (old_new & fin)), "grade_time": gtime,
                        "runner_trades": {m: [list(x) for x in v] for m, v in keep_trades.items()}})
        elif late_runners:                                    # same finished days, but new late runners to remember
            cache["runner_trades"].update({m: [list(x) for x in trades[m]] for m in late_runners})
            cache["grade_time"] = gtime
            self._save(cache)
        return out


# ---------------------------------------------------------------- replaying saved data as if it were live
def events_between(data_dir, start, end):
    """Every event the tracker saw in [start, end), from tracker.db + day files, as (time, order, kind, payload)."""
    data_dir = Path(data_dir)
    db = _ro(data_dir / "tracker.db")
    try:
        coins = [dict(r) for r in db.execute(f"SELECT {COIN_COLS} FROM coins WHERE created < ? ORDER BY created",
                                             (end,))]
        grades = collections.defaultdict(dict)
        for g in db.execute("SELECT * FROM grades ORDER BY audit DESC"):
            grades[g["mint"]][g["moment"]] = dict(g)
    finally:
        db.close()
    by_mint = {c["mint"]: c for c in coins}
    days = set(_days_between(_day(start - 86400), _day(end)))
    ev = []
    for c in coins:
        if start <= c["created"] < end:
            ev.append((c["created"], 0, "launch", c))
        if c.get("migrated") is not None and start <= c["migrated"] < end:
            ev.append((c["migrated"], 2, "migrate", c))
    for p in _files(data_dir, "snapshots", days):
        for r in _read(p):
            if r.get("ts") is not None and start <= r["ts"] < end:
                ev.append((r["ts"], 1, "snapshot", r))
    for p in _files(data_dir, "trades", days):
        for r in _read(p):
            if start <= (r.get("fetched") or 0) < end:
                ev.append((r["fetched"], 1, "download", r))
    gtimes = {}
    for p in _files(data_dir, "candles"):
        for r in _read(p):
            m, t = r.get("mint"), r.get("fetched")
            if r.get("interval") == "5m" and m and isinstance(t, (int, float)):
                gtimes[m] = min(t, gtimes.get(m, t))
    due = {}
    for m, gs in grades.items():
        if is_runner(gs) and m in by_mint:
            t = gtimes.get(m, by_mint[m]["created"] + GRADE_GIVE_UP_H * 3600)
            if start <= t < end:
                due[m] = t
    if due:
        rdays = {_day(by_mint[m]["created"]) for m in due}
        rtrades, _ = load_trades(data_dir, set(due), rdays | {_next_day(d) for d in rdays})
        for m, t in due.items():
            ev.append((t, 3, "runner", (by_mint[m], rtrades.get(m))))
    ev.sort(key=lambda e: (e[0], e[1]))
    return ev


def replay(lc, events, end, step_s=60):
    """Feed saved events to lc in time order, asking for rows every step_s of event time and at the end."""
    rows, next_due = [], None
    for t, _, kind, x in events:
        if next_due is None:
            next_due = t
        while t >= next_due:
            rows += lc.due(next_due)
            next_due += step_s
        _apply(lc, kind, x, t)
    rows += lc.due(end)
    return rows
