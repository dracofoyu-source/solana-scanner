"""24-hour grades from pump.fun candles: did the coin 10x after an alert at each decision moment?

pump.fun returns only the latest 1,000 candles, so 1-minute candles are fetched at ~15 h (they still reach back to
launch) and 5-minute candles at 24.5 h for the rest of the day. Candles are (ts_seconds, open, high, low, close), in SOL.
"""
import math
import random
import time

from tracker.config import (GRADE1M_AGE_H, GRADE5M_AGE_H, GRADE_GIVE_UP_H, GRADE_RETRY_S, HORIZON_H, MOMENTS_MIN,
                            PUMP_CANDLES, RUNNER_MULT)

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


def grade(moment_min, created, c1m, c5m, horizon_s=HORIZON_H * 3600):
    """Owner's rule: runner = 10x within 24 h after the ALERT, from the price a minute after it."""
    t_alert = created + 60 * moment_min
    t_buy, end = t_alert + 60, t_alert + horizon_s
    base, coarse = (c1m, 0) if c1m else (c5m, 1)
    if not any(c[0] <= t_alert for c in base):
        return None                                   # never traded by the decision moment: not alertable
    entry = [c for c in base if c[0] <= t_buy][-1][4]
    if entry <= 0:
        return None
    c1m_end = c1m[-1][0] + 60 if c1m else t_buy
    later = sorted([c for c in c1m if t_buy < c[0] <= end] +
                   [c for c in c5m if c[0] > t_buy and c[0] + 300 > c1m_end and c[0] <= end])
    peak = max((c[2] for c in later), default=entry)
    hit = next((c for c in later if c[2] >= RUNNER_MULT * entry), None)
    stop = hit or next((c for c in later if c[2] == peak), None)
    lows = [c[3] for c in later if stop is None or c[0] <= stop[0]]
    last = max((c for c in list(c1m) + list(c5m) if c[0] <= end), default=None)
    return {"alertable": 1, "entry": entry, "peak": peak, "runner": int(peak >= RUNNER_MULT * entry),
            "mins_to_10x": (hit[0] - t_alert) / 60 if hit else None,
            "dip": min(lows, default=entry) / entry, "p24": (last[4] if last else entry) / entry, "coarse": coarse}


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


def _write_grades(store, coin, c1m, c5m, audit):
    for m in MOMENTS_MIN:
        g = grade(m, coin["created"], c1m, c5m)
        if g:
            store.put_grade(coin["mint"], m, {**g, "graduated": int(bool(coin.get("migrated"))),
                                              "instant": coin.get("instant") or 0, "audit": audit})
    store.update_coin(coin["mint"], graded=1)


def truncated(created, c1m, c5m):
    """pump.fun returns only the latest 1,000 candles: if the 5-min series no longer reaches back to where the
    1-min series ends (or to launch, without 1-min data), part of the coin's history is missing."""
    if len(c5m) < 1000:
        return False
    reach = c1m[-1][0] + 60 if c1m else created + 300
    return c5m[0][0] > reach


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
    if truncated(c["created"], c1m, c5m):
        store.update_coin(mint, graded=2)              # 2 = history incomplete: unknown, NOT "did not run"
    else:
        _write_grades(store, c, c1m, c5m, audit=0)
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
