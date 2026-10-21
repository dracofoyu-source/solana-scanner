"""Incremental trade saver: newest-first pages from pump.fun, stopping at the last trade already saved."""
import hashlib
import time
from datetime import datetime

from tracker.config import (EARLY_FAKE_SAMPLE_PCT, PUMP_TRADES, TRADE_AGES_MIN, TRADE_DELAY_S, TRADE_GATE_M5_TXNS,
                            TRADE_MAX_PAGES, TRADE_MAX_PAGES_FIRST, TRADE_RETRY_S)

PROGRAM = {"pump": "c", "pump_amm": "a", "pump-amm": "a"}     # c = bonding curve, a = PumpSwap after graduation


def program_code(p):
    return PROGRAM.get(p, p)


def slot_key(slot_index_id):
    """Order key of a trade: Solana slot (12 digits) + position in the block (6 digits).

    pump.fun's slotIndexId is usually 22 digits but sometimes 26; the whole number can overflow SQLite's 64-bit
    integers, while the first 18 digits always fit and sort trades the same way in both formats."""
    return int((slot_index_id or "0")[:18])


def in_sample(mint):
    """A fixed ~1-in-10 sample of coins (same answer every time for the same coin)."""
    return int(hashlib.sha1(mint.encode()).hexdigest(), 16) % 100 < EARLY_FAKE_SAMPLE_PCT


def fetch_reason(coin, age_min=TRADE_AGES_MIN[0]):
    """Why this coin's trades are worth a download at this age, or None. Saved with the trades, so the lab can
    tell busy coins from the 'early fake' comparison sample.

    10 min (the full grab): busy, organic graduate, or (1 in 10) a coin that was busy earlier but is quiet now.
    60 min (top-up): only coins still busy, or organic graduates still trading. Copycat instant coins never.
    Owner 20 Oct: at 10 min it is judged as of the 10-minute snapshot (m5_at10 / peak_at10) and graduation by the time
    the job was due, so a job running late (after the 15-minute snapshot) decides like one on time. No 10-minute
    snapshot (skipped, dropped, rows from before 20 Oct): the latest one, as before."""
    if coin.get("instant"):
        return None
    first = age_min == TRADE_AGES_MIN[0]
    at10 = first and coin.get("m5_at10") is not None
    m5 = (coin["m5_at10"] if at10 else coin.get("last_m5")) or 0
    peak = (coin.get("peak_at10") if at10 else coin.get("peak_m5")) or 0
    migrated = coin.get("migrated")
    if first and migrated and coin.get("created") is not None and migrated > coin["created"] + 60 * age_min + TRADE_DELAY_S:
        migrated = None                                # graduated after the job was due: not a reason at 10 min
    if m5 >= TRADE_GATE_M5_TXNS:
        return "busy"
    if migrated and (first or m5 > 0):
        return "graduated"
    if first and not coin.get("trade_fetches") and peak >= TRADE_GATE_M5_TXNS and in_sample(coin.get("mint") or ""):
        return "sample"                                # busy earlier, quiet now: a fake start to compare against
    return None


def decided_now(coin, age_min):
    """Owner 20 Oct: can the download-or-skip choice be made when the job is scheduled? Yes, except a 10-minute job
    whose 10-minute snapshot hasn't landed yet (that one is decided when it runs, as before)."""
    return coin is None or bool(coin.get("instant")) or age_min != TRADE_AGES_MIN[0] or coin.get("m5_at10") is not None


def max_pages(age_min):
    """The first (10-minute) download may go deeper, so the busiest coins still reach their launch (owner 20 Oct)."""
    return TRADE_MAX_PAGES_FIRST if age_min == TRADE_AGES_MIN[0] else TRADE_MAX_PAGES


def gate(coin, age_min=TRADE_AGES_MIN[0]):
    return fetch_reason(coin, age_min) is not None


def _good_page(status, d, last_slot):
    """(trades newer than last_slot newest-first, reached last_slot, has_more, next_cursor) for a real page, else None.
    Strict on purpose (practice-trader review, 16 Oct): an error body, a page without pagination, "more" without a
    cursor, an empty page that says there is more, or a trade without its slot or time used to end a grab as
    COMPLETE, leaving a hidden hole that the lab reads as a quiet coin. Trades past the known one aren't looked at."""
    if status != 200 or not isinstance(d, dict) or not isinstance(d.get("trades"), list):
        return None
    pg = d.get("pagination")
    if not isinstance(pg, dict) or not isinstance(pg.get("hasMore"), bool):
        return None
    newer = []
    for t in d["trades"]:
        try:
            key = slot_key(t.get("slotIndexId"))
            ok = key > 0 and _ts(t["timestamp"]) > 0
        except (KeyError, TypeError, ValueError, AttributeError):
            return None
        if not ok:
            return None
        if last_slot is not None and key <= last_slot:
            return newer, True, pg["hasMore"], pg.get("nextCursor")
        newer.append(t)
    more, cursor = pg["hasMore"], pg.get("nextCursor")
    if more and (not newer or not cursor):
        return None
    return newer, False, more, cursor


def fetch_new_trades(http, mint, last_slot, max_pages=TRADE_MAX_PAGES):
    """Returns (new trades oldest-first, complete, pages). complete=True only when the grab reached the last saved
    trade, or (first grab) pump.fun's list ended plainly with trades on it; capped or an odd page -> False.
    pump.fun lists a coin's whole history, so "no more pages" before the known trade, or an empty first grab of a
    busy coin, is a cut-short answer."""
    out, cursor, pages = [], "0", 0
    while pages < max_pages:
        status, d = http.get_json(PUMP_TRADES.format(mint=mint),
                                  params={"limit": 100, "cursor": cursor, "minSolAmount": 0})
        pages += 1
        good = _good_page(status, d, last_slot)
        if good is None:
            return out[::-1], False, pages
        page, reached, more, cursor = good
        out.extend(page)
        if reached:
            return out[::-1], True, pages
        if not more:
            return out[::-1], last_slot is None and bool(out), pages
    return out[::-1], False, pages


def _ts(iso):
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())


def save_trades(store, mint, age_min, trades, complete, pages, now, why=None):
    ids = store.wallet_ids([t.get("userAddress") or "" for t in trades])
    rows = [[_ts(t["timestamp"]), wid, "b" if t.get("type") == "buy" else "s", float(t.get("amountSol") or 0),
             float(t.get("baseAmount") or 0), float(t.get("priceSol") or 0),
             program_code(t.get("program")), slot_key(t.get("slotIndexId"))]
            for t, wid in zip(trades, ids)]
    store.append("trades", {"mint": mint, "age": age_min, "fetched": now, "pages": pages, "complete": complete,
                            "why": why, "new": rows}, now)
    c = store.coin(mint) or {}
    last = max([c.get("last_slot") or 0] + [r[7] for r in rows]) or None
    store.update_coin(mint, last_slot=last, trade_fetches=(c.get("trade_fetches") or 0) + 1,
                      trades_saved=(c.get("trades_saved") or 0) + len(rows))
    return len(rows)


def trade_job(store, http, mint, age_min):
    c = store.coin(mint)
    why = fetch_reason(c, age_min) if c else None
    if why is None:
        store.finish(mint, "trades", age_min, 3)
        return
    if not store.disk_ok():
        store.finish(mint, "trades", age_min, 4)
        return
    cap = max_pages(age_min)
    trades, complete, pages = fetch_new_trades(http, mint, c["last_slot"], cap)
    if not complete and pages < cap:
        # a page failed: saving the newer part would move last_slot past trades we never got -> retry the whole grab
        store.reschedule(mint, "trades", age_min, store.clock() + TRADE_RETRY_S)
        return
    save_trades(store, mint, age_min, trades, complete, pages, time.time(), why=why)
    store.finish(mint, "trades", age_min, 2)
