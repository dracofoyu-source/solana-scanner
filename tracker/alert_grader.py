"""Stage 3: each live alert is graded 24 h after it was written, from its own real time (the lab's grade rule:
grader.grade, runner = 10x within 24 h from the price a minute after the alert).

Candles come from the tracker's own saved candle fetches (1-minute at 15 h, 5-minute at 25.5 h for every grading
candidate). An alerted coin the tracker won't fetch (its 5-minute grading job is finished, skipped or gave up) gets
5-minute fetches of its own until one works (a coarse grade, as the lab does without 1-minute candles). Alerts are rare,
so this barely touches pump.fun's budget. "No price data" (counted as a $50 loss) only after the tracker's give-up time
AND MAX_OWN_TRIES failed tries of our own, one per grading pass -- a PC that slept through the window still gets its
tries. One coin's error never stops the others. Runs in a background thread of the live part; it only adds grades to
the alert book. Nothing here trades.
"""
from tracker.config import GRADE5M_AGE_H, GRADE_GIVE_UP_H, HORIZON_H
from tracker.dataset import _files
from tracker.grader import _fetch, grade, non_runner, nonstandard_curve, price_lists_disagree, truncated
from tracker.live_context import _day, _next_day

GRADE_AFTER_S = GRADE5M_AGE_H * 3600 + 600         # the tracker's own 5-minute candles are fetched at 25.5 h
GIVE_UP_S = GRADE_GIVE_UP_H * 3600 + 7200           # after this, "no price data" (counted as a $50 loss)
MAX_OWN_TRIES = 3                                   # failed fetches of our own (one per pass) before giving up
MAX_DAYS = 6                                        # day files read per coin: launch day .. today, at most this many


def candles_of(data_dir, mint, days, pace=None):
    """The coin's saved candle fetches over these day files: (latest 1-minute list, [(fetched, 5-minute list)])."""
    from tracker.scanner import _matching_rows             # the fast reader (only lines naming the coin are parsed)
    c1m, c5m = None, []
    for p in _files(data_dir, "candles", days):
        for r in _matching_rows(p, mint.encode(), pace):
            if r.get("mint") != mint or not isinstance(r.get("candles"), list):
                continue
            rows = [tuple(c) for c in r["candles"]]
            if r.get("interval") == "1m":
                c1m = rows
            elif r.get("interval") == "5m":
                c5m.append((r.get("fetched") or 0, rows))
    return c1m, c5m


def days_between(created, now, cap=MAX_DAYS):
    """UTC day names from the launch day to today (a late retry lands days after the launch), at most cap of them."""
    out, d, last = [], _day(created), _day(now)
    while len(out) < cap:
        out.append(d)
        if d >= last:
            break
        d = _next_day(d)
    return set(out)


def grade_alert(alert, c1m, c5m, migrated=None):
    """The alert's grade fields from candles (5-minute fetched after the 24 h horizon), or None if they can't grade it.
    Measured from the alert's real time: moment = its age in minutes. A non-standard curve (grader.nonstandard_curve,
    migrated = the coin's migration time) is never a runner, as in the tracker's own grades."""
    age_min = (alert["alert_ts"] - alert["created"]) / 60
    usable = [rows for fetched, rows in c5m if fetched >= alert["alert_ts"] + HORIZON_H * 3600]
    if not usable:
        return None
    five = usable[0]
    one = c1m or []
    incomplete = truncated(alert["created"], one, five) or price_lists_disagree(one, five)
    odd = nonstandard_curve(alert["created"], migrated, one, [] if incomplete else five)
    if incomplete and not odd:
        return {"grade_note": "history incomplete"}
    g = grade(age_min, alert["created"], one, five)
    if g is None:
        return {"grade_note": "not alertable"}            # no trade at all by the alert time
    if odd:
        g = non_runner(g)
    return {"entry_sol": g["entry"], "peak_x": g["peak"] / g["entry"], "runner": g["runner"],
            "mins_to_10x": g["mins_to_10x"], "p24_x": g["p24"], "dip": g["dip"], "coarse": g["coarse"],
            "grade_note": "non-standard curve" if odd else None}


class AlertGrader:
    """grade_due(now): grades every alert whose coin is old enough; fetches 5-minute candles itself only for coins the
    tracker won't fetch. store: the tracker's Store (coin rows, checkpoints, candle saving); http: its own Http (shared
    budget)."""

    def __init__(self, book, store, data_dir, http=None, log=print, pace=None):
        self.book, self.store, self.dir, self.http, self.log, self.pace = book, store, data_dir, http, log, pace
        self.fetched = set()                               # coins this grader fetched itself (one success each)
        self.tries = {}                                    # mint -> failed tries of our own (fetch or error), this run
        self.errors = 0
        self.passes = 0

    def grade_due(self, now):
        done = 0
        by_mint = {}
        for a in self.book.ungraded(now - GRADE_AFTER_S):
            by_mint.setdefault(a["mint"], []).append(a)
        for mint, alerts in by_mint.items():
            try:
                done += self._grade_coin(mint, alerts, now)
            except Exception as e:  # noqa: BLE001 -- one bad coin (odd candles, a bad file) never stops the others
                self.errors += 1
                self.tries[mint] = self.tries.get(mint, 0) + 1
                if self.tries[mint] <= MAX_OWN_TRIES:
                    self.log(f"live: grading {mint[:8]} failed ({type(e).__name__}: {str(e)[:150]})")
                try:
                    done += self._give_up(mint, alerts, now)
                except Exception:  # noqa: BLE001
                    pass
        if done:
            self.log(f"live: graded {done} alert(s)")
        return done

    def _can_give_up(self, mint, coin, created, now):
        if now < created + GIVE_UP_S:
            return False
        if coin is None or self.http is None:
            return True                                    # no way to fetch it ourselves
        return self.tries.get(mint, 0) >= MAX_OWN_TRIES

    def _give_up(self, mint, alerts, now):
        if not self._can_give_up(mint, self.store.coin(mint), alerts[0]["created"], now):
            return 0
        for a in alerts:
            self.book.set_grade(a["id"], {"graded_ts": now, "grade_note": "no price data"})
        return len(alerts)

    def _grade_coin(self, mint, alerts, now):
        coin = self.store.coin(mint)
        created = alerts[0]["created"]
        c1m, c5m = candles_of(self.dir, mint, days_between(created, now), self.pace)
        if not any(f >= min(a["alert_ts"] for a in alerts) + HORIZON_H * 3600 for f, _ in c5m):
            # the tracker's own 5-minute job still pending (due or taken) and not past its give-up: it will fetch;
            # finished without candles, skipped (not a candidate when it ran), dropped or pruned: ours to fetch
            tracker_will = self.store.checkpoint_state(mint, "grade5m") in (0, 1) \
                and now < created + GRADE_GIVE_UP_H * 3600
            if not tracker_will and self.http is not None and coin is not None and mint not in self.fetched:
                rows = None
                try:
                    rows = _fetch(self.store, self.http, coin, "5m")
                finally:
                    if rows is None:
                        self.tries[mint] = self.tries.get(mint, 0) + 1
                if rows is not None:
                    self.fetched.add(mint)
                    c5m.append((now, [tuple(c) for c in rows]))
        done = 0
        for a in alerts:
            g = grade_alert(a, c1m, c5m, coin.get("migrated") if coin else None)
            if g is None:
                if not self._can_give_up(mint, coin, created, now):
                    continue
                g = {"grade_note": "no price data"}
            self.book.set_grade(a["id"], {"graded_ts": now, **g})
            done += 1
        return done
