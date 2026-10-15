"""Incremental trade saver: newest-first pages from pump.fun, stopping at the last trade already saved."""
import hashlib
import time
from datetime import datetime

from tracker.config import (EARLY_FAKE_SAMPLE_PCT, PUMP_TRADES, TRADE_AGES_MIN, TRADE_GATE_M5_TXNS, TRADE_MAX_PAGES,
                            TRADE_RETRY_S)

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
    60 min (top-up): only coins still busy, or organic graduates still trading. Copycat instant coins never."""
    if coin.get("instant"):
        return None
    m5 = coin.get("last_m5") or 0
    first = age_min == TRADE_AGES_MIN[0]
    if m5 >= TRADE_GATE_M5_TXNS:
        return "busy"
    if coin.get("migrated") and (first or m5 > 0):
        return "graduated"
    if (first and not coin.get("trade_fetches") and (coin.get("peak_m5") or 0) >= TRADE_GATE_M5_TXNS
            and in_sample(coin.get("mint") or "")):
        return "sample"                                # busy earlier, quiet now: a fake start to compare against
    return None


def gate(coin, age_min=TRADE_AGES_MIN[0]):
    return fetch_reason(coin, age_min) is not None


def fetch_new_trades(http, mint, last_slot, max_pages=TRADE_MAX_PAGES):
    """Returns (new trades oldest-first, complete, pages). complete=False when capped or a page failed."""
    out, cursor, pages = [], "0", 0
    while pages < max_pages:
        status, d = http.get_json(PUMP_TRADES.format(mint=mint),
                                  params={"limit": 100, "cursor": cursor, "minSolAmount": 0})
        pages += 1
        if status != 200 or not isinstance(d, dict):
            return out[::-1], False, pages
        page = d.get("trades") or []
        for t in page:
            if last_slot is not None and slot_key(t.get("slotIndexId")) <= last_slot:
                return out[::-1], True, pages
            out.append(t)
        pg = d.get("pagination") or {}
        if not page or not pg.get("hasMore"):
            return out[::-1], True, pages
        cursor = pg.get("nextCursor")
        if not cursor:
            return out[::-1], False, pages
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
    trades, complete, pages = fetch_new_trades(http, mint, c["last_slot"])
    if not complete and pages < TRADE_MAX_PAGES:
        # a page failed: saving the newer part would move last_slot past trades we never got -> retry the whole grab
        store.reschedule(mint, "trades", age_min, store.clock() + TRADE_RETRY_S)
        return
    save_trades(store, mint, age_min, trades, complete, pages, time.time(), why=why)
    store.finish(mint, "trades", age_min, 2)
