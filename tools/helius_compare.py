"""Helius test: did the live stream see the same trades as the tracker's 10-minute pump.fun downloads?

Read-only on both sides: the collector's folder (data/helius-test: livetrades, windows, stats.jsonl, usage.json; see
tracker/tradefeed.py) and the tracker's (data/v1: the trades day files and tracker.db's wallet list). For every coin
that was streamed AND has a complete 10-minute download, each downloaded trade inside the minutes the coin was really
streamed (HELIUS_EDGE_S left out at each end) is looked up in the stream: same wallet, same side, SOL within 0.1%.
Also: trades before the stream started (same-block snipers -- the plan fetches those once at scoring time), how long
after its block each trade arrived, and what a day of streaming costs in credits. The goal: >= 99% matched.

    python tools/helius_compare.py [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--save]
"""
import argparse
import collections
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tracker.config import (DATA_DIR, HELIUS_CREDITS_PER_CALL, HELIUS_CREDITS_PER_MB, HELIUS_DIR,  # noqa: E402
                            HELIUS_EDGE_S, TRADE_AGES_MIN)
from tracker.dataset import _files, _read, _ro, load_trades                       # noqa: E402

SOL_TOL = 0.001                    # SOL within 0.1%
GOAL = 0.99
FREE_PLAN, DEVELOPER_PLAN = 1_000_000, 10_000_000


def _day(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")


def _days(start, end):
    """The day-file names from start to end (YYYY-MM-DD, both included); None when neither is given."""
    if not start and not end:
        return None
    d = datetime.fromisoformat(start or "2026-01-01")
    last = datetime.fromisoformat(end or "2100-01-01")
    out = set()
    while d <= last and len(out) < 4000:
        out.add(d.strftime("%Y-%m-%d"))
        d += timedelta(days=1)
    return out


def _pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else None


def load_stream(hdir, days=None):
    """({mint: [(from, to)]}, {mint: created}, {mint: [(row, seen)]}) from the collector's files."""
    windows, created, streamed = collections.defaultdict(list), {}, collections.defaultdict(list)
    for p in _files(hdir, "windows", days):
        for r in _read(p):
            if r.get("mint") and isinstance(r.get("from"), (int, float)) and isinstance(r.get("to"), (int, float)):
                windows[r["mint"]].append((r["from"], r["to"]))
                created[r["mint"]] = r.get("created")
    for p in _files(hdir, "livetrades", days):
        for r in _read(p):
            for x in r.get("new") or []:
                streamed[r.get("mint")].append((x, r.get("seen")))
    return windows, created, streamed


def wallet_addrs(db_path, ids):
    ids = sorted({i for i in ids if isinstance(i, int)})
    out = {}
    if not ids:
        return out
    db = _ro(db_path)
    try:
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            out.update(db.execute(f"SELECT id, addr FROM wallets WHERE id IN ({','.join('?' * len(chunk))})",
                                  chunk).fetchall())
    finally:
        db.close()
    return out


def _same(a, b):
    return abs(a - b) <= SOL_TOL * max(abs(a), abs(b)) if (a or b) else True


def match_coin(down, live, windows, edge=HELIUS_EDGE_S):
    """Counts for one coin. down: downloaded rows with wallet ADDRESSES; live: streamed rows; windows: [(from, to)]."""
    c = collections.Counter()
    first = min(f for f, _ in windows)
    pool = collections.defaultdict(list)            # (wallet, side) -> [[ts, sol, price, used]]
    for x, _seen in live:
        pool[(x[1], x[2])].append([x[0], x[3], x[5], False])
    for x in down:
        ts, wallet, side, sol, price, prog = x[0], x[1], x[2], x[3], x[5], x[6]
        if prog != "c":
            c["pumpswap"] += 1                       # after graduation: PumpSwap's events aren't decoded yet
            continue
        if ts < first:
            c["before"] += 1
            continue
        if not any(f + edge <= ts <= t - edge for f, t in windows):
            c["edge_or_gap"] += 1
            continue
        c["judged"] += 1
        best = None
        for cand in pool.get((wallet, side), ()):
            if not cand[3] and _same(sol, cand[1]) and (best is None or abs(cand[0] - ts) < abs(best[0] - ts)):
                best = cand
        if best is None:
            c["missed"] += 1
            continue
        best[3] = True
        c["matched"] += 1
        if price and best[2] and abs(best[2] / price - 1) <= SOL_TOL:
            c["price_same"] += 1
    # streamed in the judged minutes but not in pump.fun's download
    c["extra"] = sum(1 for lst in pool.values() for cand in lst
                     if not cand[3] and any(f + edge <= cand[0] <= t - edge for f, t in windows))
    return c


def credits_summary(hdir):
    """From stats.jsonl: per run its last line (run time, credits, coins), summed."""
    runs = {}
    p = Path(hdir) / "stats.jsonl"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and "run" in r:
                runs[r["run"]] = r                   # the last line of each run has its totals
    hours = sum(r.get("up_s", 0) for r in runs.values()) / 3600
    credits = sum(r.get("credits_run", 0) for r in runs.values())
    coins = sum(r.get("coins", 0) for r in runs.values())
    mb = sum(r.get("bytes", 0) for r in runs.values()) / 1e6
    month = None
    u = Path(hdir) / "usage.json"
    if u.exists():
        try:
            month = json.loads(u.read_text(encoding="utf-8")).get("months") or None
        except (ValueError, AttributeError):
            month = None
    return {"runs": len(runs), "hours": hours, "credits": credits, "coins": coins, "mb": mb,
            "reconnects": sum(r.get("reconnects", 0) for r in runs.values()),
            "bad": sum(r.get("bad", 0) for r in runs.values()), "trades": sum(r.get("trades", 0) for r in runs.values()),
            "per_day": credits / hours * 24 if hours else None, "usage": month}


def analyze(hdir=HELIUS_DIR, tdir=DATA_DIR, days=None, db_path=None):
    windows, created, streamed = load_stream(hdir, days)
    mints = set(windows)
    tdays = set()
    for m in mints:
        t = created.get(m) or min(f for f, _ in windows[m])
        tdays |= {_day(t), _day(t + 86400)}
    trades, meta = load_trades(tdir, mints, tdays) if mints else ({}, {})
    addrs = wallet_addrs(db_path or Path(tdir) / "tracker.db", [x[1] for v in trades.values() for x in v])
    total = collections.Counter()
    per_coin = []
    for m in sorted(mints):
        f10 = [f for f in (meta.get(m) or {}).get("fetches", []) if f[2] == TRADE_AGES_MIN[0]]
        if not f10:
            total["no_download"] += 1                # quiet coins: the tracker downloads only busy ones
            continue
        if not any(f[1] for f in f10):
            total["incomplete"] += 1
            continue
        fetched = min(f[0] for f in f10 if f[1])
        wins = [(f, min(t, fetched)) for f, t in windows[m]]
        down = [[x[0], addrs.get(x[1]), *x[2:]] for x in trades.get(m, ()) if x[0] <= fetched]
        c = match_coin(down, streamed.get(m, ()), wins)
        total.update(c)
        total["coins"] += 1
        if c["judged"] and c["matched"] < c["judged"]:
            per_coin.append((c["matched"] / c["judged"], -c["judged"], m))     # worst share, then the busiest
        ct = created.get(m)
        if ct:
            total["start_delay_sum"] += min(f for f, _ in windows[m]) - ct
            total["start_delay_n"] += 1
    lags = [seen - x[0] for v in streamed.values() for x, seen in v if isinstance(seen, (int, float))]
    return {"total": total, "worst": sorted(per_coin)[:5], "streamed_coins": len(mints),
            "streamed_trades": sum(len(v) for v in streamed.values()),
            "lag": {"median": _pct(lags, 0.5), "p90": _pct(lags, 0.9), "p99": _pct(lags, 0.99)},
            "cost": credits_summary(hdir)}


def report(res):
    t, cost, lag = res["total"], res["cost"], res["lag"]
    lines = ["Helius live trade-feed test vs the tracker's 10-minute pump.fun downloads", ""]
    lines.append(f"Coins streamed: {res['streamed_coins']:,} ({res['streamed_trades']:,} trades saved). "
                 f"With a complete 10-minute download to compare: {t['coins']:,} "
                 f"(no download: {t['no_download']:,} quiet coins; cut-short downloads left out: {t['incomplete']:,}).")
    if t["judged"]:
        share = t["matched"] / t["judged"]
        verdict = "meets" if share >= GOAL else "is BELOW"
        lines.append(f"Match: {t['matched']:,} of {t['judged']:,} downloaded trades were also streamed (same wallet, "
                     f"side, SOL within 0.1%) = {share:.2%}, which {verdict} the {GOAL:.0%} goal. "
                     f"Missed: {t['missed']:,}.")
        lines.append(f"Same price too: {t['price_same'] / max(t['matched'], 1):.2%} of the matched trades. "
                     f"Streamed but not in pump.fun's download (same minutes): {t['extra']:,}.")
        if res["worst"]:
            lines.append("Worst coins: " + "; ".join(f"{m[:8]}.. {s:.0%} of {-n}" for s, n, m in res["worst"]))
    else:
        lines.append("Match: nothing to compare yet (no streamed coin has a complete 10-minute download).")
    before_all = t["before"] + t["judged"] + t["edge_or_gap"]
    delay = t["start_delay_sum"] / t["start_delay_n"] if t["start_delay_n"] else None
    lines.append(f"Before the stream started: {t['before']:,} trades "
                 f"({t['before'] / max(before_all, 1):.1%} of the curve trades; same-block snipers -- the plan fetches "
                 f"these once at scoring time). The stream started on average "
                 f"{'?' if delay is None else f'{delay:.1f}'} s after the tracker saw the launch.")
    lines.append(f"Not judged: {t['edge_or_gap']:,} within {HELIUS_EDGE_S} s of a window's edge or in a reconnect gap; "
                 f"{t['pumpswap']:,} PumpSwap trades after graduation (not decoded by this test).")
    if lag["median"] is not None:
        lines.append(f"Arrival after the block time: median {lag['median']:.1f} s, 90% within {lag['p90']:.1f} s, "
                     f"99% within {lag['p99']:.1f} s (block times are whole seconds).")
    if cost["hours"]:
        per_day = cost["per_day"]
        lines.append(f"Cost: {cost['credits']:,.0f} credits in {cost['hours']:.1f} h of streaming "
                     f"({cost['mb']:,.0f} MB, {cost['runs']} run(s), {cost['coins']:,} coins) = about {per_day:,.0f} "
                     f"credits a day, {per_day * 30:,.0f} a month: {per_day * 30 / FREE_PLAN:.0%} of the free plan "
                     f"(1M), {per_day * 30 / DEVELOPER_PLAN:.0%} of Developer (10M).")
        lines.append(f"Health: {cost['reconnects']} reconnects, {cost['bad']} undecodable trade lines of "
                     f"{cost['trades'] + cost['bad']:,}.")
    if cost["usage"]:
        lines.append("This collector's estimate by month: " + ", ".join(
            f"{k} {v.get('bytes', 0) / 1e6 * HELIUS_CREDITS_PER_MB + v.get('calls', 0) * HELIUS_CREDITS_PER_CALL:,.0f} "
            f"credits" for k, v in cost["usage"].items())
            + " (an estimate: Helius's dashboard has the real number).")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Compare the Helius test stream with the tracker's downloads.")
    ap.add_argument("--from", dest="start")
    ap.add_argument("--to", dest="end")
    ap.add_argument("--helius", default=str(HELIUS_DIR))
    ap.add_argument("--tracker", default=str(DATA_DIR))
    ap.add_argument("--save", action="store_true", help="also save the report in the collector's folder")
    a = ap.parse_args(argv)
    text = report(analyze(a.helius, a.tracker, _days(a.start, a.end)))
    print(text)
    if a.save:
        p = Path(a.helius) / f"report-{datetime.now(timezone.utc).strftime('%Y-%m-%d_%H%M')}.txt"
        p.write_text(text + "\n", encoding="utf-8")
        print(f"(saved to {p})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
