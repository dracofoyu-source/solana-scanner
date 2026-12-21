"""Fill in the trade downloads pump.fun's dead list cost the tracker (owner 29 Oct: "pump.fun's new address", then fill in
27-29 Oct). pump.fun's old trade list answered 410 from 28 Oct 03:06 EDT until the tracker moved to its website API, so
the 10- and 60-minute downloads of those days never happened; without them the coins aren't candidates, so they are
never graded either.

This writes, for each such coin, exactly the records the live downloads would have written, from the website API's
oldest-first list (tracker.trades.parse_trade, the live parser):
- age 10: the trades up to the 10-minute job's due time (created + 10 min + 40 s), dated to that time, kept like the
  live first grab (at most its 80 pages: the newest 8,000; more = complete False);
- age 60: the newer trades up to the 60-minute job's due time, when the live rule would have topped it up (busy in its
  60-minute snapshot, or graduated by then and still trading), at most 40 pages (the newest 4,000).
The keep-or-skip rules are the live ones (tracker.trades.fetch_reason), fed the coin as it was at that age. Records go
to trades/<day>.backfill.jsonl.gz (every reader globs *.jsonl.gz; the live tracker never appends there) and carry
"backfill": <when written> so the lab can leave them out. The coin's last_slot / trade_fetches / trades_saved are
updated as save_trades does.

`rearm` then hands the coins that are candidates now but were settled ungraded back to the live tracker's 24 h grading
job (checkpoint state 0, due now): it fetches their candles itself (1-minute too) at its late-grade priority.

Runs next to the live tracker (its own connection, short writes; its own budget on the website API). Dry run unless
--apply. Log: data/v1/backfill_log.jsonl. Stop it any time: Ctrl+C, or create data/v1/BACKFILL_STOP."""
import argparse
import gzip
import json
import math
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tracker.config import (DATA_DIR, GRADE5M_AGE_H, PUMP_TRADES, TRADE_AGES_MIN, TRADE_DELAY_S,  # noqa: E402
                            TRADE_MAX_PAGES, TRADE_MAX_PAGES_FIRST)
from tracker.dataset import _m5_txns  # noqa: E402
from tracker.grader import is_candidate  # noqa: E402
from tracker.http import Http  # noqa: E402
from tracker.limiter import TokenBucket  # noqa: E402
from tracker.store import Store  # noqa: E402
from tracker.trades import PAGE, SRC, _good_page, fetch_reason, launch_missing  # noqa: E402

FROM_TS = datetime(2026, 10, 27, 0, 0, tzinfo=timezone.utc).timestamp()   # look no earlier than this launch time
MAX_PAGES = 150                   # oldest-first pages per coin: past the 60-minute cut for all but the busiest coins
AGE10, AGE60 = TRADE_AGES_MIN


def _day(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")


class BackfillStore(Store):
    """The tracker's store, but its day-file lines go to <day>.backfill.jsonl.gz (never the live tracker's files)."""
    def append(self, kind, obj, ts=None):
        day = _day(ts or self.clock())
        line = json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n"
        with self.lock:
            self.buf.setdefault(self.dir / kind / f"{day}.backfill.jsonl.gz", []).append(line)


HEAD = re.compile(r'^\{"mint":"([^"]+)","age":(\d+)')   # how save_trades writes a record's start


def saved_grabs(data_dir, days):
    """{(mint, age)} of every trade record already saved (live or backfilled) on these days."""
    out = set()
    for day in days:
        for path in sorted((Path(data_dir) / "trades").glob(f"{day}*.jsonl.gz")):
            with gzip.open(path, "rt", encoding="utf-8") as f:
                for line in f:
                    m = HEAD.match(line)
                    if m:
                        out.add((m.group(1), int(m.group(2))))
                        continue
                    try:                                   # an odd start: read the whole line
                        r = json.loads(line)
                        out.add((r["mint"], int(r["age"])))
                    except (ValueError, KeyError, TypeError):
                        continue
    return out


def m5_at(data_dir, days, age_min):
    """{mint: trades in the last 5 minutes} from each coin's `age_min` snapshot (what the live rule read then)."""
    out = {}
    for day in days:
        for path in sorted((Path(data_dir) / "snapshots").glob(f"{day}*.jsonl.gz")):
            with gzip.open(path, "rt", encoding="utf-8") as f:
                for line in f:
                    if f'"age":{float(age_min)}' not in line[:120]:
                        continue
                    try:
                        r = json.loads(line)
                        out[r["mint"]] = _m5_txns(r.get("pairs"))
                    except (ValueError, KeyError, TypeError):
                        continue
    return out


def reasons(coin, saved, m5_60):
    """(why at 10 min, why at 60 min): the live rules, fed the coin as it was then; None = no download then (or the
    live tracker already saved that one)."""
    mint, created = coin["mint"], coin["created"]
    why10 = None if (mint, AGE10) in saved else fetch_reason(coin, AGE10)
    had10 = (mint, AGE10) in saved or why10 is not None
    migrated = coin.get("migrated")
    then60 = {**coin, "last_m5": m5_60.get(mint, 0), "trade_fetches": 1 if had10 else 0,
              "migrated": migrated if migrated is not None and migrated <= created + 60 * AGE60 + TRADE_DELAY_S
              else None}
    why60 = None if (mint, AGE60) in saved else fetch_reason(then60, AGE60)
    return why10, why60


def fetch_from_launch(http, mint, cut, max_pages=MAX_PAGES, stop=lambda: False):
    """(trades oldest-first up to cut, complete, pages): the website API's list from the creation trade on, until a
    trade after `cut` or the list's end. None if a page was odd (retry later; nothing is saved)."""
    out, seen, params, pages = [], set(), {"limit": PAGE, "after": "0-0-0-0"}, 0
    while pages < max_pages:
        if stop():
            return None
        status, d = http.get_json(PUMP_TRADES.format(mint=mint), params=params)
        pages += 1
        good = _good_page(status, d, None, mint)
        if good is None:
            return None
        page, _reached, more, cursor = good
        for p in page:
            if p.order not in seen:
                seen.add(p.order)
                out.append(p)
        out.sort(key=lambda p: p.order)
        if out and out[-1].row[0] > cut:
            return [p for p in out if p.row[0] <= cut], True, pages
        if not more:
            return out, True, pages
        params = {"limit": PAGE, "cursor": cursor}
    return [p for p in out if p.row[0] <= cut], False, pages


def records(coin, trades, complete, why10, why60, now):
    """The day-file records the live downloads would have written: [(fetched, record_without_rows, trades)]."""
    created = coin["created"]
    cut10, cut60 = created + 60 * AGE10 + TRADE_DELAY_S, created + 60 * AGE60 + TRADE_DELAY_S
    out, last = [], coin.get("last_slot") or 0
    first = not last                                  # the coin's first grab: it must hold the creator's launch buy

    def grab(age, why, rows, cap):
        nonlocal first
        ok = complete and len(rows) <= cap and (bool(rows) or not first)   # an empty first grab is cut short, as live
        gone = first and launch_missing(trades, coin.get("initial_buy"))  # pump.fun's list lacks the creation block
        first = False
        rows = rows[-cap:]
        return {"age": age, "pages": max(1, math.ceil(len(rows) / PAGE)), "complete": ok and not gone, "why": why,
                "launch_missing": gone}, rows

    if why10 is not None:
        meta, a = grab(AGE10, why10, [t for t in trades if t.row[0] <= cut10], TRADE_MAX_PAGES_FIRST * PAGE)
        out.append((cut10, meta, a))
        last = max([last] + [t.row[6] for t in a])
    if why60 is not None:                             # the live top-up: everything newer than the last saved trade
        meta, b = grab(AGE60, why60, [t for t in trades if t.row[0] <= cut60 and t.row[6] > last],
                       TRADE_MAX_PAGES * PAGE)
        out.append((cut60, meta, b))
    return out


def save(store, coin, recs, now):
    """Writes the records (as save_trades does) and updates the coin; returns the number of trades saved."""
    mint, n = coin["mint"], 0
    c = store.coin(mint) or {}
    last, fetches, saved = c.get("last_slot") or 0, c.get("trade_fetches") or 0, c.get("trades_saved") or 0
    for fetched, meta, trades in recs:
        ids = store.wallet_ids([t.wallet for t in trades])
        rows = [[t.row[0], wid, *t.row[1:]] for t, wid in zip(trades, ids)]
        rec = {"mint": mint, "age": meta["age"], "fetched": fetched, "pages": meta["pages"],
               "complete": meta["complete"], "why": meta["why"], "new": rows, "src": SRC, "backfill": now}
        fill = sum(1 for t in trades if t.filled)
        if fill:
            rec["price_fill"] = fill
        if meta["launch_missing"]:
            rec["launch_missing"] = True
        store.append("trades", rec, fetched)
        last = max([last] + [r[7] for r in rows])
        fetches += 1
        saved += len(rows)
        n += len(rows)
    store.update_coin(mint, last_slot=last or None, trade_fetches=fetches, trades_saved=saved)
    store.flush()
    return n


def log(data_dir, **row):
    with open(Path(data_dir) / "backfill_log.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": time.time(), **row}) + "\n")


def run_trades(store, http, since, until, apply, limit=None, stop=lambda: False, say=print):
    now = time.time()
    days = sorted({_day(t) for t in range(int(since) - 86400, int(until) + 2 * 86400, 3600)})
    saved = saved_grabs(store.dir, days)
    m5_60 = m5_at(store.dir, days, AGE60)
    with store.lock:
        coins = [dict(r) for r in store.db.execute(
            "SELECT * FROM coins WHERE created>=? AND created<? AND (instant IS NULL OR instant=0) ORDER BY created",
            (since, until))]
    todo = []
    for c in coins:
        why10, why60 = reasons(c, saved, m5_60)
        if why10 is not None or why60 is not None:
            todo.append((c, why10, why60))
    say(f"{len(coins):,} coins launched {_day(since)}..{_day(until)}; to fill in: {len(todo):,} "
        f"(10 min: {sum(1 for t in todo if t[1]):,}, 60 min: {sum(1 for t in todo if t[2]):,})")
    if not apply:
        say("Dry run: nothing fetched or written. Add --apply.")
        return {"todo": len(todo)}
    done = failed = trades_n = 0
    for c, why10, why60 in todo[:limit]:
        if stop():
            say("stopped (BACKFILL_STOP or Ctrl+C)")
            break
        cut = c["created"] + 60 * (AGE60 if why60 is not None else AGE10) + TRADE_DELAY_S
        got = fetch_from_launch(http, c["mint"], cut, stop=stop)
        if got is None:
            failed += 1
            log(store.dir, mint=c["mint"], result="odd page: retry later")
            continue
        trades, complete, pages = got
        n = save(store, c, records(c, trades, complete, why10, why60, now), time.time())
        done += 1
        trades_n += n
        log(store.dir, mint=c["mint"], result="saved", why10=why10, why60=why60, trades=n, pages=pages,
            complete=complete)
        if done % 50 == 0:
            say(f"  {done:,} coins, {trades_n:,} trades saved, {failed} to retry")
    say(f"done: {done:,} coins, {trades_n:,} trades saved, {failed} to retry (run again for those)")
    return {"todo": len(todo), "done": done, "failed": failed, "trades": trades_n}


def run_rearm(store, since, until, apply, say=print):
    """Candidates now (after the fill-in), never graded, old enough, whose 24 h grading job won't run again: hand them
    back to the live tracker (state 0, due now)."""
    now = store.clock()
    with store.lock:
        rows = [dict(r) for r in store.db.execute(
            "SELECT * FROM coins WHERE created>=? AND created<? AND graded=0 ORDER BY created",
            (since, min(until, now - GRADE5M_AGE_H * 3600)))]
    age = GRADE5M_AGE_H * 60
    picked = [c for c in rows if is_candidate(c) and store.checkpoint_state(c["mint"], "grade5m") not in (0, 1)]
    say(f"{len(rows):,} ungraded coins old enough; to hand back to the 24 h grading: {len(picked):,}")
    if not apply:
        say("Dry run: nothing changed. Add --apply.")
        return len(picked)
    for c in picked:
        store.schedule(c["mint"], "grade5m", age, now)            # pruned row: a new one
        store.reschedule(c["mint"], "grade5m", age, now)          # settled row: due again now
        log(store.dir, mint=c["mint"], result="rearmed grade5m")
    say(f"handed back: {len(picked):,}")
    return len(picked)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Fill in the tracker's trade downloads lost to pump.fun's 410 (28-29 Oct).")
    ap.add_argument("cmd", choices=["trades", "rearm"])
    ap.add_argument("--since", type=float, default=FROM_TS, help="launch time from (unix s, UTC)")
    ap.add_argument("--until", type=float, required=True, help="launch time up to (unix s): the switch-over time")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--per-min", type=float, default=40, help="website API calls a minute (its limit is 600 per IP)")
    a = ap.parse_args(argv)
    store = BackfillStore(DATA_DIR)
    stop_file = Path(DATA_DIR) / "BACKFILL_STOP"
    stop = stop_file.exists
    try:
        if a.cmd == "trades":
            http = Http({"frontend-api-v3.pump.fun": TokenBucket(a.per_min, 1)})
            run_trades(store, http, a.since, a.until, a.apply, a.limit, stop=stop)
        else:
            run_rearm(store, a.since, a.until, a.apply)
    except KeyboardInterrupt:
        print("stopped (Ctrl+C); everything saved so far stays")
    finally:
        store.close()
        if stop_file.exists():
            stop_file.unlink()


if __name__ == "__main__":
    main()
