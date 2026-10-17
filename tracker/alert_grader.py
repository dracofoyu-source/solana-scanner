"""Stage 3: each live alert is graded 24 h after it was written, from its own real time (the lab's grade rule:
grader.grade, runner = 10x within 24 h from the price a minute after the alert).

Candles come from the tracker's own saved candle fetches (1-minute at 15 h, 5-minute at 25.5 h for every grading
candidate). An alerted coin the grader doesn't fetch (not a candidate) or gave up on gets ONE 5-minute fetch of its own
(a coarse grade, as the lab does without 1-minute candles). Alerts are rare, so this barely touches pump.fun's budget.
Runs in a background thread of the live part; it only adds grades to the alert book. Nothing here trades.
"""
from tracker.config import GRADE5M_AGE_H, GRADE_GIVE_UP_H, HORIZON_H
from tracker.dataset import _files
from tracker.grader import _fetch, grade, is_candidate, truncated
from tracker.live_context import _day, _next_day

GRADE_AFTER_S = GRADE5M_AGE_H * 3600 + 600         # the tracker's own 5-minute candles are fetched at 25.5 h
GIVE_UP_S = GRADE_GIVE_UP_H * 3600 + 7200           # after this, "no price data" (counted as a $50 loss)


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


def grade_alert(alert, c1m, c5m):
    """The alert's grade fields from candles (5-minute fetched after the 24 h horizon), or None if they can't grade it.
    Measured from the alert's real time: moment = its age in minutes."""
    age_min = (alert["alert_ts"] - alert["created"]) / 60
    usable = [rows for fetched, rows in c5m if fetched >= alert["alert_ts"] + HORIZON_H * 3600]
    if not usable:
        return None
    five = usable[0]
    one = c1m or []
    if truncated(alert["created"], one, five):
        return {"grade_note": "history incomplete"}
    g = grade(age_min, alert["created"], one, five)
    if g is None:
        return {"grade_note": "not alertable"}            # no trade at all by the alert time
    return {"entry_sol": g["entry"], "peak_x": g["peak"] / g["entry"], "runner": g["runner"],
            "mins_to_10x": g["mins_to_10x"], "p24_x": g["p24"], "dip": g["dip"], "coarse": g["coarse"],
            "grade_note": None}


class AlertGrader:
    """grade_due(now): grades every alert whose coin is old enough; fetches 5-minute candles itself only for coins the
    tracker won't fetch. store: the tracker's Store (coin rows, candle saving); http: its own Http (shared budget)."""

    def __init__(self, book, store, data_dir, http=None, log=print, pace=None):
        self.book, self.store, self.dir, self.http, self.log, self.pace = book, store, data_dir, http, log, pace
        self.fetched = set()                               # coins this grader fetched itself (one success each;
                                                           # a failed fetch is tried again on the next pass)
        self.passes = 0

    def grade_due(self, now):
        done = 0
        by_mint = {}
        for a in self.book.ungraded(now - GRADE_AFTER_S):
            by_mint.setdefault(a["mint"], []).append(a)
        for mint, alerts in by_mint.items():
            coin = self.store.coin(mint)
            created = alerts[0]["created"]
            day = _day(created)
            days = {day, _next_day(day), _next_day(_next_day(day)), _next_day(_next_day(_next_day(day)))}
            c1m, c5m = candles_of(self.dir, mint, days, self.pace)
            if not any(f >= min(a["alert_ts"] for a in alerts) + HORIZON_H * 3600 for f, _ in c5m):
                # the tracker's own grader will fetch a candidate's candles until it gives up; anything else is ours
                tracker_will = coin is not None and is_candidate(coin) and not coin.get("graded") \
                    and now < created + GRADE_GIVE_UP_H * 3600
                if not tracker_will and self.http is not None and mint not in self.fetched and coin is not None:
                    rows = _fetch(self.store, self.http, coin, "5m")
                    if rows is not None:
                        self.fetched.add(mint)
                        c5m.append((now, [tuple(c) for c in rows]))
            for a in alerts:
                g = grade_alert(a, c1m, c5m)
                if g is None:
                    if now >= created + GIVE_UP_S:
                        g = {"grade_note": "no price data"}
                    else:
                        continue
                self.book.set_grade(a["id"], {"graded_ts": now, **g})
                done += 1
        if done:
            self.log(f"live: graded {done} alert(s)")
        return done
