"""24-hour grades from pump.fun candles: did the coin 10x after an alert at each decision moment?

pump.fun returns only the latest 1,000 candles, so 1-minute candles are fetched at ~15 h (they still reach back to
launch) and 5-minute candles at 24.5 h for the rest of the day. Candles are (ts_seconds, open, high, low, close), in SOL.
"""
import bisect
import math
import random
import time

from tracker.config import (GRADE1M_AGE_H, GRADE5M_AGE_H, GRADE_GIVE_UP_H, GRADE_RETRY_S, HORIZON_H, LAUNCH_PRICE,
                            MOMENTS_MIN, NONSTD_ANY_X, NONSTD_GRAD_HIGH_X, NONSTD_GRAD_X, NONSTD_MIN_CANDLES,
                            NONSTD_PRE_X,
                            PRICE_LISTS_MAX_DIFF, PUMP_CANDLES, RUNNER_MULT, RUNNER_WICK_MAX)

AUDIT_MAX_AGE_H = 72


def is_candidate(coin):
    return bool(coin.get("migrated") or (coin.get("trades_saved") or 0) > 0 or coin.get("x2_seen"))


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def parse_candles(rows):
    """(ts_s, open, high, low, close), sorted. pump.fun sometimes sends high/low = null (seen 16 Oct): they are rebuilt
    from open and close, so a candle never gets a higher price than was really traded. No time, open or close: left out."""
    out = []
    for r in rows:
        ts, o, c = _num(r.get("timestamp")), _num(r.get("open")), _num(r.get("close"))
        if ts is None or o is None or c is None:
            continue
        h, lo = _num(r.get("high")), _num(r.get("low"))
        high = max(o, c) if h is None else max(h, o, c)
        low = min(o, c) if lo is None else min(lo, o, c)
        out.append((ts / 1000, o, high, low, c))
    return sorted(out)


def _top(c):
    """A candle's top, counted at most RUNNER_WICK_MAX x where it opened or closed: tiny "dust" trades print tops
    50-4,000x above both, a price nobody could sell at."""
    return min(c[2], RUNNER_WICK_MAX * max(c[1], c[4]))


def _next_candle(later, i):
    """The candle after later[i]: the first one that starts once it has ended (the 5-minute candle that covers the
    last 1-minute candles is the same trading, never a second candle). None at the end."""
    a = later[i]
    j = i + 1
    while j < len(later) and later[j][0] < a[0] + a[5]:
        j += 1
    return later[j] if j < len(later) else None


def grade(moment_min, created, c1m, c5m, horizon_s=HORIZON_H * 3600):
    """Owner's rule: runner = 10x within 24 h after the ALERT, from the price a minute after it -- and (owner, 20 Oct)
    the 10x must be HELD: reached on two candles in a row, each candle's top counted by _top. One candle alone (seen:
    a third of all "runners", one candle 10x-4,000x up and straight back, mostly at the migration minute) is pump.fun
    candle noise, not a price anyone could sell at. peak = the best price held on two candles in a row; the 24 h price
    counts at most that peak, so an unconfirmed last print can't come back in through the money test."""
    t_alert = created + 60 * moment_min
    t_buy, end = t_alert + 60, t_alert + horizon_s
    base, coarse = (c1m, 0) if c1m else (c5m, 1)
    if not any(c[0] <= t_alert for c in base):
        return None                                   # never traded by the decision moment: not alertable
    entry = [c for c in base if c[0] <= t_buy][-1][4]
    if entry <= 0:
        return None
    c1m_end = c1m[-1][0] + 60 if c1m else t_buy
    later = sorted([(*c[:5], 60) for c in c1m if t_buy < c[0] <= end] +
                   [(*c[:5], 300) for c in c5m if c[0] > t_buy and c[0] + 300 > c1m_end and c[0] <= end])
    peak, hit, top_at = entry, None, None
    for i, a in enumerate(later):
        b = _next_candle(later, i)
        if b is None:
            continue
        held = min(_top(a), _top(b))
        if held > peak:
            peak, top_at = held, a
        if hit is None and held >= RUNNER_MULT * entry:
            hit = a
    stop = hit or top_at                              # None: it never held above the buy price -> its whole 24 h
    lows = [c[3] for c in later if stop is None or c[0] <= stop[0]]
    last = max((c for c in list(c1m) + list(c5m) if c[0] <= end), default=None)
    return {"alertable": 1, "entry": entry, "peak": peak, "runner": int(peak >= RUNNER_MULT * entry),
            "mins_to_10x": (hit[0] - t_alert) / 60 if hit else None,
            "dip": min(lows, default=entry) / entry, "p24": min(last[4] if last else entry, peak) / entry,
            "coarse": coarse}


def _fetch(store, http, coin, interval):
    status, rows = http.get_json(PUMP_CANDLES.format(mint=coin["mint"]),
                                 params={"interval": interval, "limit": 1000, "currency": "SOL",
                                         "createdTs": int((coin["created"] - 120) * 1000)})
    if status != 200 or not isinstance(rows, list):
        return None
    candles = [list(c) for c in parse_candles(rows)]
    if store.disk_ok():                                # low disk: still grade, just don't keep the raw candles
        store.append("candles", {"mint": coin["mint"], "interval": interval, "fetched": time.time(),
                                 "candles": candles})
    return candles


def grade1m_job(store, http, mint):
    c = store.coin(mint)
    if c is None or not is_candidate(c):
        _finish(store, mint, "grade1m", 3)
        return
    candles = _fetch(store, http, c, "1m")
    if candles is None:
        _finish(store, mint, "grade1m", 4)             # the 24.5 h job falls back to a coarse 5-minute grade
        return
    store.put_candles1m(mint, candles)
    _finish(store, mint, "grade1m", 2)


def _write_grades(store, coin, c1m, c5m, audit, odd=None):
    if odd is None:
        odd = nonstandard_curve(coin["created"], coin.get("migrated"), c1m, c5m)
    every = True
    for m in MOMENTS_MIN:
        g = grade(m, coin["created"], c1m, c5m)
        every = every and bool(g)
        if g:
            if odd:
                g = non_runner(g)
            store.put_grade(coin["mint"], m, {**g, "graduated": int(bool(coin.get("migrated"))),
                                              "instant": coin.get("instant") or 0, "audit": audit})
    # 3 = non-standard curve: graded, never a runner. One that hadn't traded by some moment stays 1, because the lab
    # (dataset.label_for, frozen) reads only graded=1 as "not alertable" at a moment without a grade
    store.update_coin(coin["mint"], graded=3 if odd and every else 1)


def truncated(created, c1m, c5m):
    """pump.fun returns only the latest 1,000 candles: if the 5-min series no longer reaches back to where the
    1-min series ends (or to launch, without 1-min data), part of the coin's history is missing."""
    if len(c5m) < 1000:
        return False
    reach = c1m[-1][0] + 60 if c1m else created + 300
    return c5m[0][0] > reach


def price_lists_disagree(c1m, c5m):
    """pump.fun's 5-minute candles sometimes sit at another price level than its 1-minute candles for the very same
    minutes (seen 20 Oct: 69 of ~10,000 coins, 50-400x apart). Then the 5-minute tail -- hours 15-24 of a grade --
    can't be trusted either: the coin's history is unknown (like `truncated`), NOT "did not run"."""
    if not c1m:
        return False
    ts1 = [c[0] for c in c1m]
    end1 = ts1[-1] + 60
    for c in c5m:
        if c[0] + 300 > end1:
            break
        lo, hi = bisect.bisect_left(ts1, c[0]), bisect.bisect_left(ts1, c[0] + 300)
        if lo == hi:
            continue                                  # no 1-minute trading in these 5 minutes: nothing to compare
        top1 = max(x[2] for x in c1m[lo:hi])
        if top1 <= 0 or c[2] <= 0:
            continue
        if not 1 / PRICE_LISTS_MAX_DIFF <= c[2] / top1 <= PRICE_LISTS_MAX_DIFF:
            return True
    return False


def nonstandard_curve(created, migrated, c1m, c5m, horizon_s=HORIZON_H * 3600):
    """Owner's goal: a runner is a coin that really ran. A standard pump.fun curve can't trade below its launch price
    before graduation, nor below ~0.6x it after; ~17% of graded coins close far lower (seen 15-20 Oct: one wallet,
    BwWK17..., makes ~2/3 of their trades, SOL in ~= SOL out; their "10x" starts at a median 0.02x launch, pool ~1 SOL).
    Flagged: NONSTD_MIN_CANDLES closes below NONSTD_PRE_X x launch before graduation, or below NONSTD_ANY_X x launch at
    any time, in the candles the grades read. Closes only: a low is one trade's wick. Graduation = migrated or the first
    candle opening or closing at NONSTD_GRAD_X x launch (or trading at NONSTD_GRAD_HIGH_X), whichever is first:
    migrated is missing or late for some coins that really ran and later sat at 0.6-0.9x in their pool. Checked on the
    coins' own trades: 0 of 8,195 normal coins flagged."""
    end = created + 60 * max(MOMENTS_MIN) + horizon_s
    c1m_end = c1m[-1][0] + 60 if c1m else None
    candles = sorted([(*c[:5], 60) for c in c1m if c[0] <= end] +
                     [(*c[:5], 300) for c in c5m if c[0] <= end and (c1m_end is None or c[0] + 300 > c1m_end)])
    grad = min([migrated or math.inf] + [c[0] for c in candles if max(c[1], c[4]) >= NONSTD_GRAD_X * LAUNCH_PRICE
                                         or c[2] >= NONSTD_GRAD_HIGH_X * LAUNCH_PRICE])
    # the 5-minute candle that straddles the end of the 1-minute list repeats its last close: not a second close
    closes = [c for c in candles if c[5] == 60 or c1m_end is None or c[0] >= c1m_end]
    pre = sum(1 for c in closes if c[0] + c[5] <= grad and c[4] < NONSTD_PRE_X * LAUNCH_PRICE)
    deep = sum(1 for c in closes if c[4] < NONSTD_ANY_X * LAUNCH_PRICE)
    return pre >= NONSTD_MIN_CANDLES or deep >= NONSTD_MIN_CANDLES


def non_runner(g):
    """A non-standard coin's grade: never a runner, and its 24 h price counts at most break-even (a price printed in a
    ~1 SOL pool is no price $50 could be sold at). Entry, peak and dip stay as printed, for audit."""
    return {**g, "runner": 0, "mins_to_10x": None, "p24": min(g["p24"], 1.0)}


def grade5m_job(store, http, mint):
    c = store.coin(mint)
    if c is None or not is_candidate(c):
        _finish(store, mint, "grade5m", 3)             # not a candidate = counted as "did not run"
        store.drop_candles1m(mint)
        return
    now = store.clock()
    c5m = _fetch(store, http, c, "5m")
    if c5m is None:
        if now < c["created"] + GRADE_GIVE_UP_H * 3600:
            store.reschedule(mint, "grade5m", GRADE5M_AGE_H * 60, now + GRADE_RETRY_S)
        else:
            _finish(store, mint, "grade5m", 4)
            store.drop_candles1m(mint)
        return
    c1m = store.get_candles1m(mint) or []
    incomplete = truncated(c["created"], c1m, c5m) or price_lists_disagree(c1m, c5m)
    odd = nonstandard_curve(c["created"], c.get("migrated"), c1m, [] if incomplete else c5m)   # untrusted 5m: not used
    if incomplete and not odd:
        store.update_coin(mint, graded=2)              # 2 = history incomplete: unknown, NOT "did not run"
    else:                                              # non-standard goes first: its 1-minute prices already rule out
        _write_grades(store, c, c1m, c5m, audit=0, odd=odd)   # a run (15-20 Oct: all 94 "incomplete" coins were such)
    store.drop_candles1m(mint)
    _finish(store, mint, "grade5m", 2)


def audit_mints(store, n, now, rng=random):
    with store.lock:                                   # the store's connection is shared by every thread
        rows = store.db.execute(
            "SELECT mint FROM coins WHERE created BETWEEN ? AND ? AND graded=0 AND migrated IS NULL "
            "AND trades_saved=0 AND x2_seen=0", (now - AUDIT_MAX_AGE_H * 3600, now - GRADE5M_AGE_H * 3600)).fetchall()
    mints = [r[0] for r in rows]
    return rng.sample(mints, min(n, len(mints)))


def audit_job(store, http, mint):
    """Grades a non-candidate from 5-minute candles, to check the candidate rule isn't missing runners."""
    c = store.coin(mint)
    if c is None or not store.disk_ok():
        return
    c5m = _fetch(store, http, c, "5m")
    if c5m is not None:
        _write_grades(store, c, [], c5m, audit=1)


def _finish(store, mint, kind, state):
    age = GRADE1M_AGE_H * 60 if kind == "grade1m" else GRADE5M_AGE_H * 60
    store.finish(mint, kind, age, state)
