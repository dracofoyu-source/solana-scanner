"""Stage-2 dataset: one row per (coin, moment T) with the clues known at T and the coin's 24 h label.

Read-only on the tracker's data. Coins are swept in launch order through a past-only Context (tracker/context.py).
Trades and snapshots are read one UTC day at a time (a coin's rows live in its launch day's file or the next day's),
so a week of data fits in memory. Usage:  python -m tracker.dataset [--from YYYY-MM-DD] [--to YYYY-MM-DD]
"""
import argparse
import collections
import gzip
import json
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import pandas as pd

from tracker.config import DATA_DIR, TRADE_GATE_M5_TXNS
from tracker.context import Context
from tracker.features import LAB_MOMENTS, clues
from tracker.grader import is_candidate

LABEL_MARGIN_H = 27            # grades come at 25.5 h (+ retries): younger coins are "pending"
EARLY_BUYER_S = 600            # a runner's "early buyers" = wallets that bought in its first 10 minutes
OLD_TRADE_S = 120              # traded this long before the launch we saw -> an older token, not a new launch
OLD_PAIR_S = 3600              # a DexScreener pair this much older than the launch -> the same (15 Oct: 87 such coins,
                               # e.g. USDC and JUP turning up as "creates" in the feed; real launches sit within 30 s)


def _day(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")


def _read(path):
    """Yield JSON rows; a truncated gzip member (power loss mid-write) ends the file instead of crashing."""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for line in f:
                try:
                    yield json.loads(line)
                except ValueError:
                    continue
    except (EOFError, OSError):
        return


def _files(data_dir, kind, days=None):
    paths = sorted((Path(data_dir) / kind).glob("*.jsonl.gz"))
    return [p for p in paths if days is None or p.name[:10] in days]


def load_trades(data_dir, mints, days=None):
    """{mint: sorted, de-duplicated trades}, {mint: {"complete": all fetches complete, "why": [reasons]}}."""
    rows = collections.defaultdict(dict)
    meta = {}
    for path in _files(data_dir, "trades", days):
        for r in _read(path):
            m = r.get("mint")
            if m not in mints:
                continue
            for x in r.get("new") or []:
                key = (x[0], x[1], x[2], x[3], x[4])
                rows[m].setdefault(key, tuple(x))
            info = meta.setdefault(m, {"complete": True, "why": set()})
            info["complete"] = info["complete"] and bool(r.get("complete"))
            if r.get("why"):
                info["why"].add(r["why"])
    trades = {m: sorted(v.values(), key=lambda x: (x[0], x[7] or 0)) for m, v in rows.items()}
    return trades, {m: {"complete": i["complete"], "why": sorted(i["why"])} for m, i in meta.items()}


def _slim(p):
    """Keep only what the clues and is_old() read: a saved pair carries ~3x more (every window, prices, labels)."""
    sub = lambda k, w: {w: (p.get(k) or {}).get(w)}       # noqa: E731
    return {"dex": sys.intern(p["dex"]) if isinstance(p.get("dex"), str) else p.get("dex"),
            "mc": p.get("mc"), "fdv": p.get("fdv"), "liq": p.get("liq"), "pc": p.get("pc"),
            "tx": sub("tx", "m5"), "vol": sub("vol", "h1"), "chg": sub("chg", "m5"),
            "soc": p.get("soc"), "web": p.get("web"), "boost": p.get("boost")}


def load_snaps(data_dir, mints, days=None):
    out = collections.defaultdict(dict)
    for path in _files(data_dir, "snapshots", days):
        for r in _read(path):
            if r.get("mint") in mints and r.get("ts") is not None and r["ts"] not in out[r["mint"]]:
                pairs = [_slim(p) for p in r.get("pairs") or [] if isinstance(p, dict)]
                out[r["mint"]][r["ts"]] = {"ts": r["ts"], "pairs": pairs}
    return {m: sorted(v.values(), key=lambda s: s["ts"]) for m, v in out.items()}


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
    if is_candidate(coin):
        return ("pending", None, None, None, None)           # candidate whose grade hasn't landed yet
    if (coin.get("peak_m5") or 0) >= TRADE_GATE_M5_TXNS:
        return ("unlabeled", None, None, None, None)         # early fake outside the sample: outcome unknown
    return ("assumed_no", 0, None, None, None)


def _ro(db_path):
    db = sqlite3.connect("file:" + quote(Path(db_path).as_posix(), safe="/:") + "?mode=ro", uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    return db


def build_dataset(data_dir, out_path, start, end, now=None, db_path=None):
    t_begin = time.time()
    now = now or time.time()
    data_dir = Path(data_dir)
    db = _ro(db_path or data_dir / "tracker.db")
    try:
        coins = [dict(r) for r in db.execute("SELECT * FROM coins WHERE created < ? ORDER BY created", (end,))]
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
    for c in coins:
        c["creator_wallet"] = wid.get(c.get("creator"))

    ctx = Context()
    runners = {m for m, gs in grades.items() if any(g["runner"] and not g["audit"] for g in gs.values()) and m in by_mint}
    rtrades, _ = load_trades(data_dir, runners)
    for m in runners:
        c = by_mint[m]
        if is_old(c, rtrades.get(m), None):
            continue
        early = {x[1] for x in rtrades.get(m, []) if x[2] == "b" and x[0] <= c["created"] + EARLY_BUYER_S
                 and x[1] != c["creator_wallet"]}
        ctx.add_runner(c["created"], early, c.get("creator"))

    rows, loaded_day = [], None
    trades, tmeta, snaps = {}, {}, {}
    n_window = n_with_trades = n_complete = n_old = 0
    for c in coins:
        if c["created"] >= start - 3600:                    # an hour of warm-up for the bot-wallet window
            d = _day(c["created"])
            if d != loaded_day:
                days = {d, _day(c["created"] + 86400)}
                mints = {x["mint"] for x in coins if _day(x["created"]) == d}
                trades, tmeta = load_trades(data_dir, mints, days)
                snaps = load_snaps(data_dir, mints, days)
                loaded_day = d
        old = c["created"] >= start - 3600 and is_old(c, trades.get(c["mint"]), snaps.get(c["mint"]))
        if c["created"] >= start:
            n_window += 1
            n_old += old
            tr = trades.get(c["mint"])
            n_with_trades += tr is not None
            n_complete += bool(tmeta.get(c["mint"], {}).get("complete"))
            known = ctx.at(c)
            sn = snaps.get(c["mint"], [])
            for m in LAB_MOMENTS:
                cl_ = clues(c, tr, sn, known, m)
                if not cl_["has_trades"] and not (tr is None and any(s["ts"] <= c["created"] + 60 * m for s in sn)):
                    continue                                   # nothing had happened by T: not alertable
                status, runner, peak_x, mins, coarse = label_for(c, grades.get(c["mint"], {}), m, now, old)
                cl_.pop("t_min")
                rows.append({"mint": c["mint"], "created": c["created"], "moment": m, "label_status": status,
                             "runner": runner, "peak_x": peak_x, "mins_to_10x": mins, "coarse": coarse,
                             "why": ",".join(tmeta.get(c["mint"], {}).get("why", [])) or None,
                             "trades_complete": int(bool(tmeta.get(c["mint"], {}).get("complete"))), **cl_})
        if old:
            continue                                           # an old token's "creator" and trades would skew the context
        ctx.add_launch(c)
        if c.get("migrated") and not c.get("instant"):
            ctx.add_graduation(c.get("creator"), c["migrated"])   # at() only counts graduations before each launch
        if c["created"] >= start - 3600 and trades.get(c["mint"]):
            ctx.add_trades(c["mint"], trades[c["mint"]])

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(out_path, index=False, compression="gzip")
    labels = collections.Counter(r["label_status"] for r in rows)
    runners_by_m = collections.Counter(r["moment"] for r in rows if r["label_status"] == "graded" and r["runner"] == 1)
    return {"rows": len(rows), "labels": dict(labels), "runners": dict(sorted(runners_by_m.items())),
            "coins": n_window, "coins_not_new": n_old, "coins_with_trades": n_with_trades,
            "trades_complete_share": round(n_complete / n_with_trades, 3) if n_with_trades else None,
            "seconds": round(time.time() - t_begin, 1)}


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
