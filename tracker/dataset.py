"""Stage-2 dataset: one row per (coin, moment T) with the clues known at T and the coin's 24 h label.

Read-only on the tracker's data. Coins are swept in launch order through a past-only Context (tracker/context.py).
Trades and snapshots are read one UTC day at a time (a coin's rows live in its launch day's file or the next day's) and
rows are written out day by day, so memory stays at about one day of data. Usage:
    python -m tracker.dataset [--from YYYY-MM-DD] [--to YYYY-MM-DD]

Which coins have trade clues must itself be knowable at T, or a test could learn from it. Stage 1 downloads a coin's
trades at 10 min only if it is busy then (or graduated, or in the 1-in-10 sample of "early fakes" that were busy before
and are quiet by then), so "has trades" alone means "was still busy at 10 min". Trade clues at moment T are therefore
given only to coins that were busy by T (`busy_by_t`, known at T), launched under that schedule (era v2), and whose
downloaded trades are complete from launch to T. `meta_weight` says how many coins a row stands for under that design:
10 for a sampled early fake, 0 for a coin that was due a 10-minute download and has none, 1 otherwise.

One row is built by `row_for` (with `coin_basis` / `trade_gate`), and the context is fed only through `feed_launch`,
`feed_trades` and `feed_runner` (`is_runner`, `counts_as_graduation`): live alerts (stage 3) call the same functions,
so a frozen idea sees exactly the clues it was tested on. The lab's freeze fingerprints this file: after a freeze,
any edit here stops live alerts until the next learn.
"""
import argparse
import bisect
import collections
import csv
import gzip
import json
import os
import sqlite3
import sys
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from tracker.config import DATA_DIR, EARLY_FAKE_SAMPLE_PCT, GRADE_GIVE_UP_H, TRADE_AGES_MIN, TRADE_GATE_M5_TXNS
from tracker.context import Context
from tracker.features import COIN_KEYS, CTX_KEYS, LAB_MOMENTS, SNAP_KEYS, TRADE_KEYS, _get, clues
from tracker.grader import is_candidate

LABEL_MARGIN_H = 27            # grades come at 25.5 h (+ retries): younger coins are "pending"
EARLY_BUYER_S = 600            # a runner's "early buyers" = wallets that bought in its first 10 minutes
OLD_TRADE_S = 120              # traded this long before the launch we saw -> an older token, not a new launch
OLD_PAIR_S = 3600              # a DexScreener pair this much older than the launch -> the same (15 Oct: 87 such coins,
                               # e.g. USDC and JUP turning up as "creates" in the feed; real launches sit within 30 s)
TRADE_V2_FROM = 1792093800     # 15 Oct 2026 19:50 UTC: coins launched after the trade-schedule change (first fetch
                               # with a reason 19:48:41, last old-schedule fetch 19:46:44). Earlier coins ("v1": the
                               # overnight spike and the 2/5/10-min schedule) got trades by other rules: no trade clues.
SAMPLE_WEIGHT = 100 // EARLY_FAKE_SAMPLE_PCT
FIRST_FETCH_MIN = TRADE_AGES_MIN[0]

CLUE_COLUMNS = COIN_KEYS + CTX_KEYS + TRADE_KEYS + SNAP_KEYS + ("busy_by_t",)   # the only columns a test may learn from
COLUMNS = (["mint", "created", "moment", "label_status", "runner", "peak_x", "mins_to_10x", "coarse",
            "meta_era", "meta_weight", "meta_trades_ok", "meta_why",
            "meta_entry_sol", "meta_p24_x", "meta_migrated_s", "meta_sol_usd"] + list(CLUE_COLUMNS))
SOL_USD_RANGE = (20, 2000)      # px/pxn of a SOL-quoted pair = the SOL price; a USDC-quoted pair gives ~1 and is skipped
COIN_COLS = "mint, created, creator, name, symbol, sol_amount, instant, migrated, graded, peak_m5, trades_saved, x2_seen"


def _day(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")


# ---------------------------------------------------------------- reading day files
_GZ_MAGIC = b"\x1f\x8b\x08"
_STEP = 1 << 16


def _inflate(raw, start, end):
    """Decompress one gzip member found at raw[start:end] -> (bytes, offset after it, or None if it never finished)."""
    d = zlib.decompressobj(31)
    out, i = [], start
    try:
        while i < end and not d.eof:
            j = min(i + _STEP, end)
            out.append(d.decompress(raw[i:j]))
            i = j
    except zlib.error:                                     # bad data or a wrong checksum
        return b"".join(out), None
    return b"".join(out), (i - len(d.unused_data) if d.eof else None)


def _next_member(raw, start):
    """Offset of the next gzip member that really decodes (the 3 magic bytes can also occur inside compressed data)."""
    i = raw.find(_GZ_MAGIC, start)
    while i >= 0:
        d = zlib.decompressobj(31)
        try:
            head = d.decompress(raw[i:i + _STEP])
            if d.eof or head[:1] == b"{":
                return i
        except zlib.error:
            pass
        i = raw.find(_GZ_MAGIC, i + 1)
    return len(raw)


def _read(path, problems=None):
    """Yield the JSON rows of a day file. A day file is many gzip members (one per flush): a member cut short by a power
    loss -- and followed by members written after the restart -- keeps its readable whole lines, and reading goes on at
    the next good member. Each damaged member adds 1 to problems["damaged"]."""
    try:
        raw = memoryview(Path(path).read_bytes())
    except OSError:
        return
    pos = 0
    while pos < len(raw):
        out, end = _inflate(raw, pos, len(raw))
        if end is None:
            nxt = _next_member(raw.obj, pos + 1)
            out, _ = _inflate(raw, pos, nxt)                   # only this member's own bytes: no garbage from the next
            out = out[:out.rfind(b"\n") + 1]                   # a half-written last line is dropped
            if problems is not None:
                problems["damaged"] = problems.get("damaged", 0) + 1
            end = nxt
        for line in out.splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict):
                yield r
        pos = end


def _files(data_dir, kind, days=None):
    paths = sorted((Path(data_dir) / kind).glob("*.jsonl.gz"))
    return [p for p in paths if days is None or p.name[:10] in days]


def load_trades(data_dir, mints, days=None, problems=None):
    """{mint: sorted trades}, {mint: {"fetches": [(fetched, complete, age, why)] by time, "why": [reasons],
    "seen_at": [when each trade (in the sorted order) was first downloaded]}}.

    A trade seen in two fetches counts once; repeats inside one fetch are separate trades (a bot buying the same
    amount several times in one second), so each key keeps the largest number of copies any single fetch had.
    seen_at is the first download that really contained the trade: ~1% of trades turn up only in a later download
    although they happened before an earlier one, and dating them to the earlier download would be a look-ahead."""
    best = collections.defaultdict(dict)
    first = collections.defaultdict(dict)                     # mint -> trade key -> first download that had it
    meta = {}
    for path in _files(data_dir, "trades", days):
        for r in _read(path, problems):
            m = r.get("mint")
            if m not in mints:
                continue
            fetched = r.get("fetched") or 0
            copies = collections.defaultdict(list)
            for x in r.get("new") or []:
                copies[(x[0], x[1], x[2], x[3], x[4])].append(tuple(x))
            keep, seen = best[m], first[m]
            for key, lst in copies.items():
                if len(lst) > len(keep.get(key, ())):
                    keep[key] = lst
                if key not in seen or fetched < seen[key]:
                    seen[key] = fetched
            info = meta.setdefault(m, {"fetches": [], "why": set()})
            info["fetches"].append((fetched, bool(r.get("complete")), r.get("age"), r.get("why")))
            if r.get("why"):
                info["why"].add(r["why"])
    trades = {m: sorted((x for lst in v.values() for x in lst), key=lambda x: (x[0], x[7] or 0)) for m, v in best.items()}
    return trades, {m: {"fetches": sorted(i["fetches"]), "why": sorted(i["why"]),
                        "seen_at": [first[m][x[:5]] for x in trades.get(m, [])]} for m, i in meta.items()}


def _slim(p):
    """Keep only what the clues and is_old() read: a saved pair carries ~3x more (every window, prices, labels)."""
    sub = lambda k, w: {w: _get(p, k, w)}                 # noqa: E731  (odd shapes become None, never a crash)
    return {"dex": sys.intern(p["dex"]) if isinstance(p.get("dex"), str) else p.get("dex"),
            "mc": p.get("mc"), "fdv": p.get("fdv"), "liq": p.get("liq"), "pc": p.get("pc"),
            "tx": sub("tx", "m5"), "vol": sub("vol", "h1"), "chg": sub("chg", "m5"),
            "soc": p.get("soc"), "web": p.get("web"), "boost": p.get("boost"), "img": p.get("img"),
            "px": p.get("px"), "pxn": p.get("pxn")}


def load_snaps(data_dir, mints, days=None, problems=None):
    out = collections.defaultdict(dict)
    for path in _files(data_dir, "snapshots", days):
        for r in _read(path, problems):
            if r.get("mint") in mints and r.get("ts") is not None and r["ts"] not in out[r["mint"]]:
                pairs = [_slim(p) for p in r.get("pairs") or [] if isinstance(p, dict)]
                out[r["mint"]][r["ts"]] = {"ts": r["ts"], "pairs": pairs}
    return {m: sorted(v.values(), key=lambda s: s["ts"]) for m, v in out.items()}


def grade_times(data_dir):
    """{mint: when its grade was written}: the grader writes grades right after a coin's 5-minute candle download."""
    out = {}
    for path in _files(data_dir, "candles"):
        for r in _read(path):
            m, t = r.get("mint"), r.get("fetched")
            if r.get("interval") == "5m" and m and isinstance(t, (int, float)):
                out[m] = min(t, out.get(m, t))
    return out


def seen_times(trades, fetches):
    """For each trade, the first download at or after it (when the tracker could have known it); None if none."""
    times = sorted(f[0] for f in fetches)
    out = []
    for x in trades:
        i = bisect.bisect_left(times, x[0])
        out.append(times[i] if i < len(times) else None)
    return out


# ---------------------------------------------------------------- what each row may know
def is_old(coin, trades, snaps):
    """True when the coin existed well before the launch the feed reported (an established token, not a new coin).
    Both tells are visible before an alert could fire, so a live alerter can run the same check at moment T."""
    if trades and trades[0][0] < coin["created"] - OLD_TRADE_S:
        return True
    for s in snaps or []:
        for p in s.get("pairs") or []:
            pc = p.get("pc") if isinstance(p, dict) else None
            if isinstance(pc, (int, float)) and pc / 1000 < coin["created"] - OLD_PAIR_S:
                return True
    return False


def _m5_txns(pairs):
    """Trades in the last 5 minutes over all pairs (as stage 1 counts them), ignoring odd values instead of crashing."""
    n = 0
    for p in pairs or []:
        tx = _get(p, "tx", "m5")
        if isinstance(tx, dict):
            n += sum(v for v in (tx.get("buys"), tx.get("sells")) if isinstance(v, (int, float)) and v == v)
    return n


def busy_by(coin, snaps, t_end):
    """Known at t_end: a snapshot so far showed >= TRADE_GATE_M5_TXNS trades in 5 minutes, or the coin had graduated."""
    if coin.get("migrated") is not None and coin["migrated"] <= t_end:
        return True
    return any(s["ts"] <= t_end and _m5_txns(s["pairs"]) >= TRADE_GATE_M5_TXNS for s in snaps or [])


def design_weight(coin, fetches, snaps):
    """How many coins this one stands for under stage 1's 10-minute download rule (spec §5)."""
    first = [f for f in fetches if f[2] == FIRST_FETCH_MIN]
    why = first[0][3] if first else None
    if why == "sample":
        return SAMPLE_WEIGHT                                   # 1 in 10 early fakes is downloaded: each stands for 10
    if why in ("busy", "graduated"):
        return 1
    if busy_by(coin, snaps, coin["created"] + 60 * FIRST_FETCH_MIN):
        return 0                                               # due a download (early fake outside the sample, or lost)
    return 1


def coverage(fetches):
    """(start_ok, covered_to): did the first download reach the coin's first trade, and until when are trades unbroken.
    A capped download (newest first, page limit) misses the start, or leaves a gap after the previous download."""
    if not fetches or not fetches[0][1]:
        return False, None
    to = fetches[0][0]
    for fetched, complete, _, _ in fetches[1:]:
        if not complete:
            break
        to = fetched
    return True, to


def label_for(coin, grades, moment, now, old=False):
    """(label_status, runner, peak_x, mins_to_10x, coarse) -- see the stage-2a plan's Global Constraints."""
    g = grades.get(moment)
    info = (g["runner"], round(g["peak"] / g["entry"], 3) if g["entry"] else None, g["mins_to_10x"], g["coarse"]) \
        if g else (None, None, None, None)
    if old:
        return ("not_new", None, None, None, None)           # not a launch at all: kept out of every test
    if coin.get("instant"):
        return ("instant",) + info
    if now < coin["created"] + LABEL_MARGIN_H * 3600:
        return ("pending", None, None, None, None)
    if coin.get("graded") == 2:
        return ("incomplete", None, None, None, None)
    if g:
        return ("graded",) + info
    if coin.get("graded") == 1:
        return ("not_alertable", None, None, None, None)     # graded, but it hadn't traded by T
    if is_candidate(coin):                                   # candidate whose grade hasn't landed (yet)
        late = now > coin["created"] + (GRADE_GIVE_UP_H + 2) * 3600
        return ("grade_failed" if late else "pending", None, None, None, None)
    if (coin.get("peak_m5") or 0) >= TRADE_GATE_M5_TXNS:
        return ("unlabeled", None, None, None, None)         # early fake outside the sample: outcome unknown
    return ("assumed_no", 0, None, None, None)


def sol_usd(snaps, t_end):
    """The SOL price in dollars from the latest snapshot by t_end (priceUsd / priceNative of a SOL-quoted pair)."""
    seen = [s for s in snaps or [] if s["ts"] <= t_end]
    for p in (max(seen, key=lambda s: s["ts"])["pairs"] if seen else []):
        try:
            v = float(p.get("px")) / float(p.get("pxn"))
        except (TypeError, ValueError, ZeroDivisionError):
            continue
        if SOL_USD_RANGE[0] <= v <= SOL_USD_RANGE[1]:
            return round(v, 4)
    return None


# ---------------------------------------------------------------- one row: the same code for the lab and live alerts
NO_WALLET_ID = -1               # the creator is known but never appeared in a saved trade: matches no trade's wallet


def creator_wallet_id(creator, lookup):
    """The creator's wallet id for the clues: lookup(addr) -> id or None. A creator whose address has no id yet never
    traded in any saved download -- so not in this coin by T either -- and gets NO_WALLET_ID, which gives the same
    clues as a known id with no trades (creator_sold 0). Without it, whether creator_sold is 0 or missing would depend
    on that wallet trading somewhere LATER (the lab reads the wallets table after the fact; live can't)."""
    if not creator:
        return None
    wid = lookup(creator)
    return NO_WALLET_ID if wid is None else wid


def coin_basis(coin, fetches, snaps, v2_from=TRADE_V2_FROM, weight=None):
    """What every moment's row of a coin shares: (era, design weight, first download reached launch, trades unbroken
    to). fetches = [(fetched, complete, age, why)] by time, as load_trades' meta gives them. A live trade stream that
    sees every coin passes weight=1: the 1-in-10 download sample is how the lab stands in for coins it never saw."""
    era = "v2" if coin["created"] >= v2_from else "v1"
    if weight is None:
        weight = design_weight(coin, fetches, snaps) if era == "v2" else 0
    elif era != "v2":
        weight = 0
    start_ok, covered_to = coverage(fetches)
    return era, weight, start_ok, covered_to


def trade_gate(coin, trades, snaps, moment, basis):
    """(busy by T, in the trade group, trade clues allowed): trade clues need a busy v2 coin of weight > 0 whose
    downloaded trades are unbroken from launch to T -- and not empty: a busy coin with no downloaded trades at all is
    broken data (7 "complete" empty downloads before the 16 Oct strict-pages fix), not "no snipers, creator kept"."""
    era, weight, start_ok, covered_to = basis
    t_end = coin["created"] + 60 * moment
    busy = busy_by(coin, snaps, t_end)
    in_group = era == "v2" and weight > 0 and busy
    return busy, in_group, in_group and start_ok and covered_to >= t_end and bool(trades)


def row_for(coin, trades, snaps, known, moment, basis):
    """One (coin, moment) row -- clues and meta -- exactly as the lab sees it, or None when nothing was seen by T (not
    alertable). known = Context.at(coin): facts from before the launch. Labels are the batch build's job.

    coin must carry "creator_wallet" (creator_wallet_id: the id, NO_WALLET_ID, or None when the creator is unknown):
    without it the creator's own buys would count as snipers. The meta_* fields describe the LAB's sampling and are not clues: a live row must never be
    filtered on them (a free live 2-minute row has meta_weight 0 because no download exists yet); frozen rules read
    CLUE_COLUMNS only."""
    if "creator_wallet" not in coin:
        raise KeyError("row_for: coin needs 'creator_wallet' (the creator's wallet id, or None when unknown)")
    busy, in_group, ok = trade_gate(coin, trades, snaps, moment, basis)
    t_end = coin["created"] + 60 * moment
    cl_ = clues(coin, trades if ok else None, snaps, known, moment)
    if not cl_["has_trades"] and not any(s["ts"] <= t_end for s in snaps or []):
        return None
    cl_.pop("t_min")
    cl_.pop("has_trades")
    return {"meta_era": basis[0], "meta_weight": basis[1], "meta_trades_ok": int(ok) if in_group else None,
            "meta_sol_usd": sol_usd(snaps, t_end), "busy_by_t": int(busy), **cl_}


def feed_runner(ctx, coin, trades, grade_time=None):
    """Tell ctx about a runner: the wallets that bought in its first EARLY_BUYER_S (not its creator) become "proven" once
    its grade exists -- at grade_time, or at the give-up time when that's unknown (later, never earlier). Old tokens
    are skipped (returns False). coin needs "creator_wallet", the creator's wallet id."""
    if is_old(coin, trades, None):
        return False
    early = {x[1] for x in trades or [] if x[2] == "b" and x[0] <= coin["created"] + EARLY_BUYER_S
             and x[1] != coin["creator_wallet"]}
    ctx.add_runner(coin["created"], early, coin.get("creator"),
                   visible_at=grade_time if grade_time is not None else coin["created"] + GRADE_GIVE_UP_H * 3600)
    return True


def is_runner(grades):
    """grades = {moment: grade row}: a runner by a normal (not audit) grade at any moment."""
    return any(g["runner"] and not g["audit"] for g in grades.values())


def counts_as_graduation(coin):
    """A graduation that says something about the creator: an instant one (the creator bought the whole curve at
    launch) doesn't count."""
    return bool(coin.get("migrated")) and not coin.get("instant")


def feed_launch(ctx, coin):
    """A launch enters ctx -- never an old token's (check is_old first) -- with its graduation if already known. One that
    happens later goes in via ctx.add_graduation(creator, migrated) when counts_as_graduation(coin)."""
    ctx.add_launch(coin)
    if counts_as_graduation(coin):
        ctx.add_graduation(coin.get("creator"), coin["migrated"])


def feed_trades(ctx, coin, trades, seen_at):
    """Downloaded trades enter ctx, each known only from the download it first appeared in: seen_at[i] is that
    download's time (load_trades' meta "seen_at"; live feeds each download as it lands, with its own time).

    Old tokens: the lab judges is_old with all of a coin's data; live can only judge with what it has by then. Their
    trades arrive with the download that shows them old, so live drops them like the lab does; only an old token's
    launch can slip into the 2- and 5-minute contexts (a creator/name count; ~0.3% of launches are old tokens)."""
    if trades:
        ctx.add_trades(coin["mint"], trades, seen_at=seen_at)


# ---------------------------------------------------------------- the build
def _ro(db_path):
    db = sqlite3.connect("file:" + quote(Path(db_path).as_posix(), safe="/:") + "?mode=ro", uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    return db


def build_dataset(data_dir, out_path, start, end, now=None, db_path=None, v2_from=TRADE_V2_FROM):
    t_begin = time.time()
    now = now or time.time()
    data_dir = Path(data_dir)
    db = _ro(db_path or data_dir / "tracker.db")
    try:
        coins = [dict(r) for r in db.execute(f"SELECT {COIN_COLS} FROM coins WHERE created < ? ORDER BY created", (end,))]
        grades = collections.defaultdict(dict)
        for g in db.execute("SELECT * FROM grades ORDER BY audit DESC"):   # normal grades overwrite audit ones
            grades[g["mint"]][g["moment"]] = dict(g)
        creators = {c["creator"] for c in coins if c.get("creator")}
        wid = {}
        cl = list(creators)
        for i in range(0, len(cl), 500):
            chunk = cl[i:i + 500]
            wid.update(dict(db.execute(f"SELECT addr, id FROM wallets WHERE addr IN ({','.join('?' * len(chunk))})",
                                       chunk).fetchall()))
    finally:
        db.close()
    by_mint = {c["mint"]: c for c in coins}
    by_day = collections.defaultdict(set)
    for c in coins:
        by_day[_day(c["created"])].add(c["mint"])
    for c in coins:
        c["creator_wallet"] = creator_wallet_id(c.get("creator"), wid.get)
    problems = {}

    ctx = Context()
    runners = {m for m, gs in grades.items() if is_runner(gs) and m in by_mint}
    gtimes = grade_times(data_dir)
    rdays = {_day(by_mint[m]["created"] + k * 86400) for m in runners for k in (0, 1)}
    rtrades, _ = load_trades(data_dir, runners, rdays, problems)
    for m in runners:
        feed_runner(ctx, by_mint[m], rtrades.get(m), gtimes.get(m))

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    part = Path(str(out_path) + ".part")
    labels, runners_by_m, eras, trade_rows = (collections.Counter() for _ in range(4))
    n_rows = n_window = n_with_trades = n_old = n_capped = n_quiet = 0
    rows, loaded_day = [], None
    trades, tmeta, snaps = {}, {}, {}
    with gzip.open(part, "wt", encoding="utf-8", newline="") as f:
        out = csv.DictWriter(f, fieldnames=COLUMNS)
        out.writeheader()
        for c in coins:
            if c["created"] >= start - 3600:                    # an hour of warm-up for the bot-wallet window
                d = _day(c["created"])
                if d != loaded_day:
                    out.writerows(rows)                         # one day at a time: rows never pile up in memory
                    rows.clear()
                    days = {d, _day(c["created"] + 86400)}
                    mints = by_day[d]
                    trades, tmeta = load_trades(data_dir, mints, days, problems)
                    snaps = load_snaps(data_dir, mints, days, problems)
                    loaded_day = d
            sn = snaps.get(c["mint"], [])
            old = c["created"] >= start - 3600 and is_old(c, trades.get(c["mint"]), sn)
            if c["created"] >= start:
                n_window += 1
                n_old += old
                tr = trades.get(c["mint"])
                n_with_trades += tr is not None
                fetches = tmeta.get(c["mint"], {}).get("fetches", [])
                basis = coin_basis(c, fetches, sn, v2_from)
                eras[basis[0]] += 1
                known = ctx.at(c)
                capped = False
                for m in LAB_MOMENTS:
                    _, in_group, ok = trade_gate(c, tr, sn, m, basis)
                    capped |= in_group and not ok
                    row = row_for(c, tr, sn, known, m, basis)
                    if row is None:
                        n_quiet += 1
                        continue                               # nothing seen by T: not alertable
                    status, runner, peak_x, mins, coarse = label_for(c, grades.get(c["mint"], {}), m, now, old)
                    g = grades.get(c["mint"], {}).get(m) or {}
                    labels[status] += 1
                    runners_by_m[m] += status == "graded" and runner == 1
                    trade_rows[m] += ok
                    rows.append({"mint": c["mint"], "created": c["created"], "moment": m, "label_status": status,
                                 "runner": runner, "peak_x": peak_x, "mins_to_10x": mins, "coarse": coarse,
                                 "meta_why": ",".join(tmeta.get(c["mint"], {}).get("why", [])) or None,
                                 "meta_entry_sol": g.get("entry"), "meta_p24_x": g.get("p24"),
                                 "meta_migrated_s": round(c["migrated"] - c["created"], 3)
                                 if c.get("migrated") is not None else None, **row})
                n_capped += capped
            if old:
                continue                                       # an old token's "creator" and trades would skew the context
            feed_launch(ctx, c)                                # at() only counts graduations before each launch
            if c["created"] >= start - 3600:
                feed_trades(ctx, c, trades.get(c["mint"]), tmeta.get(c["mint"], {}).get("seen_at"))
        out.writerows(rows)
        n_rows = sum(labels.values())
    os.replace(part, out_path)                                 # a crash never leaves a half file under the real name
    return {"rows": n_rows, "labels": dict(labels), "runners": {m: n for m, n in sorted(runners_by_m.items()) if n},
            "coins": n_window, "coins_not_new": n_old, "coins_by_era": dict(eras), "coins_with_trades": n_with_trades,
            "rows_with_trade_clues": dict(sorted(trade_rows.items())), "coins_trades_incomplete": n_capped,
            "quiet_skipped": n_quiet, "damaged_file_parts": problems.get("damaged", 0), "seconds": round(time.time() - t_begin, 1)}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build the stage-2 dataset (read-only on the tracker's data).")
    ap.add_argument("--from", dest="start", help="YYYY-MM-DD (UTC), default: earliest coin")
    ap.add_argument("--to", dest="end", help="YYYY-MM-DD (UTC, exclusive), default: now")
    a = ap.parse_args(argv)
    parse = lambda s: datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()  # noqa: E731
    start = parse(a.start) if a.start else 0
    end = parse(a.end) if a.end else time.time()
    tag = f"{a.start or 'all'}_{a.end or 'now'}"
    summary = build_dataset(DATA_DIR, DATA_DIR.parent / "lab" / f"dataset_{tag}.csv.gz", start, end)
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    sys.exit(main())
