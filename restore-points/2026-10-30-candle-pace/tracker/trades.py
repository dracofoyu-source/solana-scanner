"""Incremental trade saver: newest-first pages from pump.fun, stopping at the last trade already saved.

Since 29 Oct 2026 the pages come from pump.fun's website API (config.PUMP_TRADES); the old swap-api list answers 410.
Each trade is turned into the row the old list gave. Checked on 40 coins' 26-27 Oct grabs (32,198 trades): time, side,
SOL, tokens, program, order key and the lab's order equal; known differences, all from pump.fun's side:
- price_sol: the spot price after the trade, rounded by pump.fun to ~11-12 significant digits (~1e-9 relative); some
  PumpSwap pools give no price at all -- then the trade's fill price (SOL / tokens) stands in, counted per record
  ("price_fill"); the old list had none of these.
- wallet: the transaction's signer. Mostly the old wallet (99.65% with PUMP_PER_COIN_WALLETS), but a relayer that signs
  for many users is one wallet here (seen once in 40 coins), and a few wallets come back renamed.
- the coin's whole creation block, its creator's launch buy included, is missing for some coins (6 of 40): a first grab
  without the creator's launch buy is saved as NOT complete ("launch_missing"), so the lab gives that coin no trade
  clues rather than clues from a list without its start (dataset.coverage reads only the first grab's flag)."""
import hashlib
import time
from collections import namedtuple

from tracker.config import (EARLY_FAKE_SAMPLE_PCT, PUMP_PER_COIN_WALLETS, PUMP_TRADES, SOL_QUOTES, TRADE_AGES_MIN,
                            TRADE_DELAY_S, TRADE_GATE_M5_TXNS, TRADE_MAX_PAGES, TRADE_MAX_PAGES_FIRST, TRADE_RETRY_S)

PROGRAM = {"pump": "c", "pump_amm": "a", "pump-amm": "a"}     # c = bonding curve, a = PumpSwap after graduation
PAGE = 100                                                     # trades a page (the API's maximum)
SRC = "fe-v3"                                                  # saved with each grab: which pump.fun list it came from

# one parsed trade: wallet address, the saved row without its wallet id, its exact place on the tape, and whether its
# price is the fill price (pump.fun gave none)
Trade = namedtuple("Trade", "wallet row order filled", defaults=(False,))


def program_code(p):
    return PROGRAM.get(p, p)


def slot_key(slot_index_id):
    """Order key of a trade: Solana slot (12 digits) + position in the block (6 digits).

    pump.fun's slotIndexId is usually 22 digits but sometimes 26; the whole number can overflow SQLite's 64-bit
    integers, while the first 18 digits always fit and sort trades the same way in both formats."""
    return int((slot_index_id or "0")[:18])


def v3_slot_key(t):
    """The same key from the website API's numbers: block (slot) x 1e6 + the transaction's index in it (equal to the
    old slotIndexId's first 18 digits on all 625 trades checked, 29 Oct)."""
    block, tx = int(t["blockId"]), int(t["txIndex"])
    if block <= 0 or not 0 <= tx < 10**6:
        raise ValueError(f"block {block} / tx {tx} out of range")
    return block * 10**6 + tx


def _amount(a, decimals=None):
    """{"raw": "17376518166910", "decimals": 6} -> 17376518.16691 (the same float as the old decimal strings)."""
    d = a.get("decimals", decimals)
    if d is None:
        raise ValueError("amount without decimals")
    return int(a["raw"]) / 10 ** int(d)


def parse_trade(t, mint):
    """A website-API trade -> Trade, or None for an event that isn't a swap. Raises (KeyError, TypeError, ValueError,
    AttributeError) on a trade it can't read, which makes the whole page a bad one (never a hole that looks quiet).

    Row: [ts, side, sol, tokens, price_sol, program, slot_key] -- the old row's order without its wallet id."""
    if t.get("kind", "swap") != "swap":
        return None
    side = {"buy": "b", "sell": "s"}[t["side"]]
    ts = int(t["blockTimeMs"]) // 1000
    if ts <= 0:
        raise ValueError("no time")
    tokens = _amount(t["baseAmount"])
    if (t.get("quote") or {}).get("id") in SOL_QUOTES:
        sol, price = _amount(t["quoteAmount"], 9), t.get("priceQuote")
    else:                                         # a curve priced in USDC & co (a few %): its SOL value, priced per token
        sol, price = float(t.get("valueNative") or 0), None
    filled = price is None or price == ""         # some PumpSwap pools come without a price (29 Oct: 7 of 15 graduated
    price = (sol / tokens if tokens > 0 else 0.0) if filled else float(price)   # coins): the fill price stands in
    wallet = t["trader"]["address"]
    if wallet in PUMP_PER_COIN_WALLETS:
        wallet = f"{wallet}:{mint}"
    order = (int(t["blockId"]), int(t["txIndex"]), int(t["eventIndex"]), int(t.get("legIndex") or 0))
    return Trade(wallet, [ts, side, sol, tokens, price, program_code(t.get("venue")), v3_slot_key(t)], order, filled)


def launch_missing(trades, initial_buy):
    """True when the coin's creator bought at launch (coins.initial_buy tokens, from the new-coin feed) but no buy of
    exactly that many tokens is among these trades: pump.fun's website list lacks the coin's creation block (29 Oct:
    6 of 40 coins). In the old list's complete first grabs that buy was there for 902 of 903 coins (26 Oct)."""
    if not initial_buy or initial_buy <= 0:
        return False
    return not any(t.row[1] == "b" and abs(t.row[3] - initial_buy) <= 1e-6 * initial_buy for t in trades)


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


def _good_page(status, d, last_slot, mint):
    """(trades newer than last_slot newest-first, reached last_slot, has_more, next_cursor) for a real page, else None.
    Strict on purpose (practice-trader review, 16 Oct): an error body, a page without its cursor, an empty page that
    says there is more, an answer not from pump.fun's own index, or a trade it can't read used to end a grab as
    COMPLETE, leaving a hidden hole that the lab reads as a quiet coin. Trades past the known one aren't looked at.
    The website API ends a coin's list with cursor None; any other cursor is opaque text for the next page."""
    if status != 200 or not isinstance(d, dict) or not isinstance(d.get("trades"), list):
        return None
    if d.get("source") != "indexed" or "cursor" not in d:
        return None
    cursor = d["cursor"]
    if cursor is not None and not (isinstance(cursor, str) and cursor):
        return None
    newer = []
    for t in d["trades"]:
        try:
            p = parse_trade(t, mint)
        except (KeyError, TypeError, ValueError, AttributeError):
            return None
        if p is None:
            continue                                  # not a swap: not a trade of the coin
        if last_slot is not None and p.row[6] <= last_slot:
            return newer, True, cursor is not None, cursor
        newer.append(p)
    if cursor is not None and not d["trades"]:
        return None
    return newer, False, cursor is not None, cursor


def fetch_new_trades(http, mint, last_slot, max_pages=TRADE_MAX_PAGES):
    """Returns (new trades oldest-first, complete, pages) as Trade tuples. complete=True only when the grab reached the
    last saved trade, or (first grab) pump.fun's list ended plainly with trades on it; capped or an odd page -> False.
    pump.fun lists a coin's whole history, so "no more pages" before the known trade, or an empty first grab of a
    busy coin, is a cut-short answer. Sorted by the tape (block, transaction, event, leg), never by page order."""
    out, seen, params, pages = [], set(), {"limit": PAGE}, 0
    done = lambda complete: (sorted(out, key=lambda p: p.order), complete, pages)   # noqa: E731
    while pages < max_pages:
        status, d = http.get_json(PUMP_TRADES.format(mint=mint), params=params)
        pages += 1
        good = _good_page(status, d, last_slot, mint)
        if good is None:
            return done(False)
        page, reached, more, cursor = good
        for p in page:
            if p.order not in seen:                   # a trade on two pages (the list grew between calls) counts once
                seen.add(p.order)
                out.append(p)
        if reached:
            return done(True)
        if not more:
            return done(last_slot is None and bool(out))
        params = {"limit": PAGE, "cursor": cursor}
    return done(False)


def save_trades(store, mint, age_min, trades, complete, pages, now, why=None, launch_gone=False):
    ids = store.wallet_ids([t.wallet for t in trades])
    rows = [[t.row[0], wid, *t.row[1:]] for t, wid in zip(trades, ids)]
    rec = {"mint": mint, "age": age_min, "fetched": now, "pages": pages, "complete": complete, "why": why, "new": rows,
           "src": SRC}
    fill = sum(1 for t in trades if t.filled)
    if fill:
        rec["price_fill"] = fill
    if launch_gone:
        rec["launch_missing"] = True
    store.append("trades", rec, now)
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
    gone = c["last_slot"] is None and launch_missing(trades, c.get("initial_buy"))   # a first grab without its start
    save_trades(store, mint, age_min, trades, complete and not gone, pages, time.time(), why=why, launch_gone=gone)
    store.finish(mint, "trades", age_min, 2)
