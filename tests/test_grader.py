import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import gzip
import json
import random
import tempfile
from tests._t import run
from tracker.config import LAUNCH_PRICE
from tracker.grader import (_fetch, audit_job, audit_mints, grade, grade1m_job, grade5m_job, is_candidate,
                            nonstandard_curve, parse_bars, parse_candles, passing, price_lists_disagree, truncated)
from tracker.store import Store


class V3Http:
    """pump.fun's website candles API (29 Oct) over rows [ts_s, o, h, l, c]: at most `count` bars ending at the bar that
    holds `to`, oldest first, hasOlder while older bars exist, source "indexed"."""
    def __init__(self, rows, source="indexed", headers=None, status=200, extra=None):
        self.rows, self.calls, self.source, self.status = sorted(rows), [], source, status
        self.last_headers, self.extra = headers or {}, extra or {}
    def get_json(self, url, params=None, timeout=20):
        self.calls.append(params)
        if self.status != 200:
            return self.status, None
        upto = [r for r in self.rows if r[0] * 1000 <= params["to"]]
        page = upto[-params["count"]:]
        bars = [{"openTimeMs": int(r[0] * 1000), "open": str(r[1]), "high": str(r[2]), "low": str(r[3]),
                 "close": str(r[4]), "volumeUsd": "1", "trades": 1, "final": True, "isCorrection": False,
                 "pool": {"chainId": "solana:x", "address": "P"}} for r in page]
        return 200, {"candles": bars, "hasOlder": len(upto) > len(page), "source": self.source, **self.extra}


def CandleHttp(ts_list):                            # the old tests' flat candles at price 1, now from the website API
    return V3Http([[t, 1, 1, 1, 1] for t in ts_list])


def five_http(rows):
    return V3Http(rows)


def flat(ts_list, price=1.0):
    return [[t, price, price, price, price] for t in ts_list]


def test_runner_from_2min():
    # owner, 20 Oct: the 10x must be HELD -- on two candles in a row
    c1m = flat(range(0, 601, 60)) + [[1200, 1.0, 12.0, 1.0, 11.0], [1260, 11.0, 13.0, 10.0, 11.0]]
    g = grade(2, 0, c1m, [])
    assert g["entry"] == 1.0 and g["runner"] == 1 and g["mins_to_10x"] == 18.0 and g["coarse"] == 0
    assert g["peak"] == 12.0 and g["dip"] == 1.0 and g["p24"] == 11.0 and g["alertable"] == 1


def test_one_candle_spike_is_not_a_runner():
    # seen 20 Oct: a third of the "runners" were one candle jumping 10x-4,000x and falling straight back
    c1m = flat(range(0, 601, 60)) + [[1200, 1.0, 40.0, 1.0, 4.0], [1260, 4.0, 5.0, 0.5, 0.6]]
    g = grade(2, 0, c1m, [])
    assert g["runner"] == 0 and g["mins_to_10x"] is None
    assert g["peak"] == 5.0                          # the best price it held on two candles in a row


def test_dust_wicks_far_above_open_and_close_dont_count():
    # tiny trades print tops 50x-500x above where the candle opened and closed: a top counts at most 3x those
    c1m = flat(range(0, 601, 60)) + [[1200, 1.0, 50.0, 1.0, 1.0], [1260, 1.0, 60.0, 1.0, 1.0]]
    g = grade(2, 0, c1m, [])
    assert g["runner"] == 0 and g["peak"] == 3.0


def test_last_candle_alone_is_not_held():
    # the final candle in the window has no second candle: unconfirmed, and the 24 h price can't sneak it back in
    c1m = flat(range(0, 601, 60)) + [[1200, 1.0, 12.0, 1.0, 11.0]]
    g = grade(2, 0, c1m, [])
    assert g["runner"] == 0 and g["peak"] == 1.0 and g["p24"] == 1.0


def test_overlapping_candles_are_not_two_in_a_row():
    # the 5-minute candle that covers the last 1-minute candles is the same trading, not a second candle
    c1m = flat(range(0, 57481, 60))
    c1m[-1] = [57480, 1.0, 12.0, 1.0, 11.0]           # the 1-minute data ends at 57540 with one spike
    c5m = flat(range(0, 86401, 300))
    c5m[191] = [57300, 1.0, 12.0, 1.0, 11.0]          # the same spike inside the 5-minute candle 57300-57600
    assert grade(2, 0, c1m, c5m)["runner"] == 0


def test_not_runner():
    c1m = flat(range(0, 601, 60)) + [[1200, 1.0, 9.0, 0.5, 0.2]]
    g = grade(2, 0, c1m, [])
    assert g["runner"] == 0 and g["mins_to_10x"] is None and g["dip"] == 0.5 and abs(g["p24"] - 0.2) < 1e-9


def test_not_alertable():
    assert grade(5, 0, flat([400, 460]), []) is None


def test_peak_only_in_5m_tail():
    c1m = flat(range(0, 57541, 60))
    assert len(c1m) == 960
    c5m = flat(range(0, 70201, 300))
    c5m[-2] = [69900, 1.0, 11.0, 1.0, 10.5]
    c5m[-1] = [70200, 10.5, 11.5, 10.0, 11.0]
    g = grade(2, 0, c1m, c5m)
    assert g["runner"] == 1 and g["coarse"] == 0


def test_beyond_24h_ignored():
    c1m = flat(range(0, 57541, 60))
    c5m = flat(range(0, 90001, 300))
    c5m[-2] = [89700, 1.0, 11.0, 1.0, 10.5]
    c5m[-1] = [90000, 10.5, 11.5, 10.0, 11.0]
    assert grade(2, 0, c1m, c5m)["runner"] == 0


def test_coarse_when_no_1m():
    c5m = [[0, 1.0, 1.0, 1.0, 2.0], [300, 2.0, 30.0, 2.0, 25.0], [600, 25.0, 30.0, 24.0, 26.0]]
    g = grade(2, 0, [], c5m)
    assert g["coarse"] == 1 and g["entry"] == 2.0 and g["runner"] == 1


def test_price_lists_disagree():
    # seen 20 Oct (69 of ~10,000 coins): pump.fun's 5-minute candles sat 50-400x away from its 1-minute candles for
    # the very same minutes, so the 5-minute tail (hours 15-24) can't be trusted either
    c1m = flat(range(0, 3601, 60))
    c5m = flat(range(0, 86401, 300))
    assert not price_lists_disagree(c1m, c5m)
    assert not price_lists_disagree([], c5m)                  # nothing to compare with
    away = [list(c) for c in c5m]
    away[2] = [600, 86.0, 86.0, 86.0, 86.0]
    assert price_lists_disagree(c1m, away)
    late = [list(c) for c in c5m]
    late[100] = [30000, 86.0, 86.0, 86.0, 86.0]                # after the 1-minute data ends: nothing to compare
    assert not price_lists_disagree(c1m, late)
    close = [list(c) for c in c5m]
    close[2] = [600, 1.0, 1.8, 1.0, 1.0]                       # within 2x: the same trades
    assert not price_lists_disagree(c1m, close)


def test_parse_candles():
    rows = [{"timestamp": 120000, "open": "1", "high": "3", "low": "0.5", "close": "2", "volume": "9"},
            {"timestamp": 60000, "open": "1", "high": "1", "low": "1", "close": "1", "volume": "1"}]
    assert parse_candles(rows) == [(60.0, 1.0, 1.0, 1.0, 1.0), (120.0, 1.0, 3.0, 0.5, 2.0)]


def test_parse_candles_with_empty_values():
    # seen live 16 Oct: pump.fun sends some candles with high/low = null (open == close); 51 coins' grading crashed
    rows = [{"timestamp": 60000, "open": "2", "high": None, "low": None, "close": "3", "volume": "0.19"},
            {"timestamp": 120000, "open": None, "high": "5", "low": "1", "close": "4", "volume": "1"},
            {"timestamp": 180000, "open": "4", "high": "nan", "low": "", "close": "4", "volume": "1"},
            {"timestamp": None, "open": "1", "high": "1", "low": "1", "close": "1", "volume": "1"}]
    # high/low rebuilt from open and close (never a higher price than was really traded); a candle without an
    # open or close, or without a time, is left out
    assert parse_candles(rows) == [(60.0, 2.0, 3.0, 2.0, 3.0), (180.0, 4.0, 4.0, 4.0, 4.0)]


def test_is_candidate():
    base = {"migrated": None, "trades_saved": 0, "x2_seen": 0}
    assert is_candidate({**base, "migrated": 5.0})
    assert is_candidate({**base, "trades_saved": 3})
    assert is_candidate({**base, "x2_seen": 1})
    assert not is_candidate(base)


def mk(**coin):
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    s = Store(pathlib.Path(d.name))
    s.add_coin({"mint": "m", "created": 0.0, **coin})
    return d, s


def test_grade1m_job_caches_candles():
    d, s = mk(trades_saved=1)
    s.schedule("m", "grade1m", 900, 54000.0)
    h = CandleHttp(range(0, 3601, 60))
    grade1m_job(s, h, "m")
    p = h.calls[0]
    assert (p["res"], p["count"], p["measure"]) == ("1m", 300, "price_native")
    assert 54000 * 1000 < p["to"] < 54060 * 1000              # inside the bar holding 15 h: where the old list ended
    assert len(s.get_candles1m("m")) == 61
    assert s.db.execute("SELECT state FROM checkpoints").fetchone()[0] == 2
    s.close()


def test_grade1m_job_skips_non_candidate():
    d, s = mk()
    s.schedule("m", "grade1m", 900, 54000.0)
    h = CandleHttp([])
    grade1m_job(s, h, "m")
    assert h.calls == [] and s.db.execute("SELECT state FROM checkpoints").fetchone()[0] == 3
    s.close()


def test_grade5m_job_writes_grades():
    d, s = mk(trades_saved=1)
    s.put_candles1m("m", flat(range(0, 3601, 60)))
    s.schedule("m", "grade5m", 1470, 88200.0)
    grade5m_job(s, CandleHttp(range(0, 86401, 300)), "m")
    assert s.db.execute("SELECT COUNT(*) FROM grades WHERE mint='m' AND coarse=0").fetchone()[0] == 6
    assert s.coin("m")["graded"] == 1 and s.get_candles1m("m") is None
    s.close()


def test_audit_mints_and_job():
    d, s = mk()                                     # "m": created 0, not a candidate
    s.add_coin({"mint": "cand", "created": 0.0, "trades_saved": 2})
    s.add_coin({"mint": "young", "created": 200000.0})
    now = 30 * 3600.0
    assert audit_mints(s, 10, now, rng=random.Random(1)) == ["m"]
    audit_job(s, CandleHttp(range(0, 86401, 300)), "m")
    row = s.db.execute("SELECT audit, coarse FROM grades WHERE mint='m' AND moment=2").fetchone()
    assert tuple(row) == (1, 1)
    s.close()



def test_window_is_24h_after_alert():
    # owner's rule: 10x within 24 h after the ALERT (not after launch)
    c1m = flat(range(0, 3661, 60))
    c5m = flat(range(0, 89701, 300))
    c5m[-2] = [89400, 1.0, 11.0, 1.0, 10.5]
    c5m[-1] = [89700, 10.5, 11.0, 10.2, 10.6]        # 24 h 55 min after launch = 23 h 55 min after a 60-min alert
    assert grade(60, 0, c1m, c5m)["runner"] == 1
    assert grade(2, 0, c1m, c5m)["runner"] == 0      # for a 2-min alert that's past 24 h


class FailHttp:
    def __init__(self): self.calls = 0
    def get_json(self, url, params=None, timeout=20):
        self.calls += 1
        return 0, None


def mk_at(now, **coin):
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    s = Store(pathlib.Path(d.name), clock=lambda: now, **({"disk_free_gb": coin.pop("disk")} if "disk" in coin else {}))
    s.add_coin({"mint": "m", "created": 0.0, **coin})
    s.schedule("m", "grade5m", 25.5 * 60, 25.5 * 3600)
    s.take_due("grade5m", now, 10)
    return d, s


def test_grade5m_failure_retries_later():
    now = 25.6 * 3600
    d, s = mk_at(now, trades_saved=1)
    s.put_candles1m("m", flat(range(0, 3601, 60)))
    grade5m_job(s, FailHttp(), "m")
    state, due = s.db.execute("SELECT state, due FROM checkpoints").fetchone()
    assert state == 0 and abs(due - (now + 1200)) < 1
    assert s.get_candles1m("m") is not None and s.coin("m")["graded"] == 0
    s.close()


def test_grade5m_gives_up_after_80h():
    """A real "no data" answer (pump.fun's index has no bars for a coin that traded) past 80 h: gives up as always."""
    d, s = mk_at(81 * 3600.0, trades_saved=1)
    s.put_candles1m("m", flat(range(0, 3601, 60)))
    grade5m_job(s, V3Http([]), "m")
    assert s.db.execute("SELECT state FROM checkpoints").fetchone()[0] == 4
    assert s.get_candles1m("m") is None
    s.close()


def test_passing_failures():
    """30 Oct: only failures about the moment (429s after Http's tries, a timeout or lost connection = status 0, 5xx)
    earn retries past GRADE_GIVE_UP_H; anything about the coin or the answer doesn't."""
    for why in ("http 429", "http 0", "http 500", "http 503"):
        assert passing(why), why
    for why in ("http 404", "http 400", "http 200", "empty for a coin that traded", "degraded", "source 'x'",
                "odd bar", "page cap before launch", "error KeyError", "", None):
        assert not passing(why), why


def test_grade5m_passing_failure_past_80h_is_retried_until_the_cap():
    """30 Oct backlog: three 429s (Http's tries), a timeout or a 5xx past 80 h is retried 20 min later, not dropped,
    and the coin's 1-minute candles are kept."""
    for status in (429, 0, 503):
        now = 81 * 3600.0
        d, s = mk_at(now, trades_saved=1)
        s.put_candles1m("m", flat(range(0, 3601, 60)))
        grade5m_job(s, V3Http([], status=status), "m")
        state, due = s.db.execute("SELECT state, due FROM checkpoints").fetchone()
        assert state == 0 and abs(due - (now + 1200)) < 1, status
        assert s.get_candles1m("m") is not None and s.coin("m")["graded"] == 0
        s.close()


def test_grade5m_passing_failure_past_the_168h_cap_gives_up():
    d, s = mk_at(168.5 * 3600, trades_saved=1)
    s.put_candles1m("m", flat(range(0, 3601, 60)))
    grade5m_job(s, V3Http([], status=429), "m")
    assert s.db.execute("SELECT state FROM checkpoints").fetchone()[0] == 4
    assert s.get_candles1m("m") is None
    s.close()


def test_truncated_still_flags_old_saved_lists():
    """The old list's 1,000-candle limit: saved pre-29 Oct lists (alert grader, regrade) still go through it; a website
    list never has 1,000 bars, so it never fires there."""
    old5 = flat(range(4 * 3600, 4 * 3600 + 1000 * 300, 300))
    assert truncated(0, [], old5) and not truncated(0, flat(range(0, 3601, 60)), old5[:999])


def test_grade5m_page_cap_before_launch_is_retried_never_graded():
    """A website list that still has older bars after the page cap (3 full pages, launch not reached): retried, never
    'incomplete', never a grade."""
    d, s = mk_at(25.6 * 3600, trades_saved=1)
    s.put_candles1m("m", flat(range(0, 3601, 60)))
    h = V3Http([[t, 1, 1, 1, 1] for t in range(600, 91801, 60)])   # more bars than 3 pages hold, none at launch
    grade5m_job(s, h, "m")
    assert len(h.calls) == 3                                       # CANDLE_MAX_PAGES["5m"]
    assert s.coin("m")["graded"] == 0 and s.db.execute("SELECT state FROM checkpoints").fetchone()[0] == 0
    s.close()


def test_grade5m_price_lists_disagree_marks_incomplete():
    d, s = mk_at(25.6 * 3600, trades_saved=1)
    s.put_candles1m("m", flat(range(0, 3601, 60)))
    rows = [[t, 86.0, 86.0, 86.0, 86.0] for t in range(0, 86401, 300)]   # a whole other price level
    grade5m_job(s, V3Http(rows), "m")
    assert s.coin("m")["graded"] == 2               # unknown, NOT "did not run" and NOT a 86x runner
    assert s.db.execute("SELECT COUNT(*) FROM grades").fetchone()[0] == 0
    assert s.get_candles1m("m") is None
    s.close()


def lp(ts_list, x):
    """Candles at x times a standard curve's launch price."""
    return flat(ts_list, x * LAUNCH_PRICE)


def test_nonstandard_curve():
    # seen 15-20 Oct: ~17% of graded coins close far below the price a standard curve can reach (one wallet, a ~1 SOL
    # pool); their "10x" is no run
    std = lp(range(0, 3601, 60), 1.0) + lp(range(3600, 7201, 60), 3.0)
    assert not nonstandard_curve(0, None, std, [])
    stray = [list(c) for c in std]
    stray[5][4] = 0.3 * LAUNCH_PRICE                          # one close only: one bad print can't decide
    assert not nonstandard_curve(0, None, stray, [])
    assert nonstandard_curve(0, None, lp(range(0, 121, 60), 1.0) + lp(range(180, 3601, 60), 0.3), [])
    low = lp(range(0, 121, 60), 1.0) + lp(range(180, 3601, 60), 0.8)
    assert nonstandard_curve(0, None, low, [])                # below launch before graduation
    assert not nonstandard_curve(0, 150.0, low, [])           # in its pool after migrating: still above the floor
    ran = lp(range(0, 601, 60), 1.0) + lp(range(660, 1201, 60), 14.0) + lp(range(1260, 3601, 60), 0.7)
    assert not nonstandard_curve(0, None, ran, [])            # graduated (14x) with migrated missing, then 0.7x
    dumped = lp(range(0, 601, 60), 1.0) + lp(range(660, 1201, 60), 14.0) + lp(range(1260, 3601, 60), 0.4)
    assert nonstandard_curve(0, None, dumped, [])             # below the floor even after graduating
    wicks = [[t, LAUNCH_PRICE, LAUNCH_PRICE, 0.1 * LAUNCH_PRICE, LAUNCH_PRICE] for t in range(0, 3601, 60)]
    assert not nonstandard_curve(0, None, wicks, [])          # closes only: a low is one trade
    assert not nonstandard_curve(0, None, std, lp(range(91800, 94801, 300), 0.3))   # after the grades' window
    assert nonstandard_curve(0, None, [], lp(range(0, 86401, 300), 0.3))                          # 5-minute only
    two = [list(c) for c in std]
    two[5][4] = two[9][4] = 0.3 * LAUNCH_PRICE
    assert nonstandard_curve(0, None, two, [])                # exactly two closes are enough
    day = lp(range(0, 54001, 60), 2.0)                        # 1-minute candles to hour 15, then the 5-minute tail
    assert nonstandard_curve(0, None, day, lp(range(0, 54001, 300), 2.0) + lp(range(54300, 86401, 300), 0.3))
    assert not nonstandard_curve(0, None, day, lp(range(0, 54001, 300), 0.3) + lp(range(54300, 86401, 300), 2.0))
    last = [list(c) for c in day]
    last[-1][4] = 0.3 * LAUNCH_PRICE                          # one stray last close, repeated by the 5-minute candle
    tail = lp(range(0, 53701, 300), 2.0) + [[54000, 2.0 * LAUNCH_PRICE, 2.0 * LAUNCH_PRICE, 0.3 * LAUNCH_PRICE,
                                             0.3 * LAUNCH_PRICE]]       # 54000-54300 straddles the 1-minute end
    assert not nonstandard_curve(0, None, last, tail)
    sold = lp(range(0, 481, 60), 5.0) + [[540, 10 * LAUNCH_PRICE, 14.7 * LAUNCH_PRICE, 8 * LAUNCH_PRICE,
                                          9 * LAUNCH_PRICE]] + lp(range(600, 3601, 60), 0.8)
    assert not nonstandard_curve(0, None, sold, [])           # graduation candle sold into (opens 10x, closes 9x)
    five = lp([0], 1.0) + lp(range(300, 3601, 300), 0.8)
    assert not nonstandard_curve(0, 750.0, [], five)          # a candle still open at migration isn't "before" it
    assert nonstandard_curve(0, None, [], five)


def test_grade5m_nonstandard_is_graded_never_a_runner():
    d, s = mk_at(25.6 * 3600, trades_saved=1)
    c1m = lp(range(0, 121, 60), 1.0) + lp(range(180, 3601, 60), 0.02)
    c1m[10:12] = [[600, 0.02 * LAUNCH_PRICE, 0.5 * LAUNCH_PRICE, 0.02 * LAUNCH_PRICE, 0.4 * LAUNCH_PRICE],
                  [660, 0.4 * LAUNCH_PRICE, 0.5 * LAUNCH_PRICE, 0.3 * LAUNCH_PRICE, 0.4 * LAUNCH_PRICE]]
    s.put_candles1m("m", c1m)                                 # a "20x" from 0.02x launch, held on two candles
    rows = lp(range(0, 86401, 300), 0.3)
    assert grade(5, 0.0, c1m, rows)["runner"] == 1            # what the runner rule alone says
    grade5m_job(s, V3Http(rows), "m")
    assert s.coin("m")["graded"] == 3                         # 3 = non-standard curve: graded, never a runner
    got = s.db.execute("SELECT runner, mins_to_10x, p24 FROM grades WHERE moment=5").fetchone()
    assert tuple(got) == (0, None, 1.0)                       # its 24 h price counts at most break-even
    assert s.db.execute("SELECT COUNT(*) FROM grades WHERE runner=1").fetchone()[0] == 0
    s.close()


def test_grade5m_nonstandard_uses_the_coins_migration_time():
    # a real run to 11x (never a 12x candle), then its pool at 0.7x: normal once migrated, so still a runner
    c1m = lp(range(0, 241, 60), 1.0) + lp(range(300, 1141, 60), 11.0) + lp(range(1200, 3601, 60), 0.7)
    rows = lp([0], 1.0) + lp(range(300, 901, 300), 11.0) + lp(range(1200, 86401, 300), 0.7)
    for migrated, want in ((1200.0, 1), (None, 3)):
        d, s = mk_at(25.6 * 3600, trades_saved=1, migrated=migrated)
        s.put_candles1m("m", c1m)
        grade5m_job(s, five_http(rows), "m")
        assert s.coin("m")["graded"] == want
        assert s.db.execute("SELECT MAX(runner) FROM grades").fetchone()[0] == (want == 1)
        s.close()


def test_grade5m_nonstandard_not_alertable_at_every_moment_stays_1():
    # the lab reads only graded=1 as "not alertable" at a moment without a grade (dataset.label_for)
    d, s = mk_at(25.6 * 3600, trades_saved=1)
    c1m = lp(range(420, 3601, 60), 0.02)                      # first trade after the 5-minute moment
    s.put_candles1m("m", c1m)
    grade5m_job(s, five_http(lp(range(300, 86401, 300), 0.02)), "m")
    assert s.coin("m")["graded"] == 1
    assert [r[0] for r in s.db.execute("SELECT moment FROM grades ORDER BY moment")] == [10, 15, 30, 60]
    assert tuple(s.db.execute("SELECT MAX(runner), MAX(p24) <= 1.0 FROM grades").fetchone()) == (0, 1)
    s.close()


def test_grade5m_untrusted_5m_list_cant_flag():
    # the 5-minute list at a whole other (lower) level: unknown, as before -- only the 1-minute list may decide
    d, s = mk_at(25.6 * 3600, trades_saved=1)
    s.put_candles1m("m", lp(range(0, 3601, 60), 2.0))
    grade5m_job(s, five_http(lp(range(0, 86401, 300), 0.01)), "m")
    assert s.coin("m")["graded"] == 2
    assert s.db.execute("SELECT COUNT(*) FROM grades").fetchone()[0] == 0
    s.close()


def test_grade5m_low_disk_still_grades():
    d, s = mk_at(25.6 * 3600, trades_saved=1, disk=lambda: 1.0)
    s.put_candles1m("m", flat(range(0, 3601, 60)))
    grade5m_job(s, CandleHttp(range(0, 86401, 300)), "m")
    assert s.db.execute("SELECT COUNT(*) FROM grades").fetchone()[0] == 6
    s.flush()
    assert not list((pathlib.Path(d.name) / "candles").glob("*.gz"))   # raw candles skipped when disk is low
    s.close()


# ---------------------------------------------------------------- pump.fun's website API (29 Oct switch)
def test_parse_bars():
    rows = [{"openTimeMs": 120000, "open": "1", "high": "3", "low": "0.5", "close": "2", "pool": {"address": "P"}},
            {"openTimeMs": 60000, "open": "2", "high": None, "low": None, "close": "3"},
            {"openTimeMs": None, "open": "1", "high": "1", "low": "1", "close": "1"},
            {"openTimeMs": 180000, "open": None, "high": "5", "low": "1", "close": "4"}]
    assert parse_bars(rows) == [(60.0, 2.0, 3.0, 2.0, 3.0), (120.0, 1.0, 3.0, 0.5, 2.0)]
    two_pools = [{"openTimeMs": 60000, "open": "1", "high": "2", "low": "1", "close": "2"},
                 {"openTimeMs": 60000, "open": "2", "high": "5", "low": "0.5", "close": "4"}]
    assert parse_bars(two_pools) == [(60.0, 1.0, 5.0, 0.5, 4.0)]          # one minute is one candle


def test_fetch_pages_back_to_launch_and_cuts_where_the_old_list_ended():
    coin = {"mint": "m", "created": 0.0, "trades_saved": 1}
    h = CandleHttp(range(0, 30 * 3600, 60))                    # 30 h of 1-minute bars
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    s = Store(pathlib.Path(d.name))
    c1m = _fetch(s, h, coin, "1m")
    assert [c[0] for c in c1m] == list(range(0, 54001, 60))    # launch .. the bar holding 15 h (901 bars)
    assert len(h.calls) == 4                                   # 300 + 300 + 300 + 1
    for a, b in zip(h.calls, h.calls[1:]):                     # each page asks for the minute before the last one's
        assert b["to"] < a["to"] and (a["to"] - b["to"]) >= 300 * 60 * 1000 - 1000
    h5 = CandleHttp(range(0, 30 * 3600, 300))
    c5m = _fetch(s, h5, coin, "5m")
    assert c5m[0][0] == 0 and c5m[-1][0] == 91800 and len(h5.calls) == 2   # .. 25.5 h
    s.flush()
    recs = [json.loads(x) for x in gzip.open(next((pathlib.Path(d.name) / "candles").glob("*.gz")), "rt")]
    assert [list(r)[:4] for r in recs] == [["mint", "interval", "fetched", "candles"]] * 2
    assert recs[0]["src"] == "fe-v3" and all(len(c) == 5 for c in recs[0]["candles"])   # the tuner reads 5 numbers
    s.close()


def test_answers_that_mean_retry_later():
    """Any of these is None (retry later, never a grade), writes no candle record and never raises."""
    coin = {"mint": "m", "created": 0.0, "trades_saved": 1}
    rows = [[t, 1, 1, 1, 1] for t in range(0, 3601, 60)]
    cases = {f"http {st}": V3Http(rows, status=st) for st in (0, 400, 403, 404, 410, 429, 503)}
    cases["not pump.fun's own index"] = V3Http(rows, source="vendor")
    cases["no source"] = V3Http(rows, source=None)
    cases["degraded"] = V3Http(rows, headers={"x-degraded": "trade_api"})

    class Shape(V3Http):
        def __init__(self, fn): super().__init__(rows); self.fn = fn
        def get_json(self, url, params=None, timeout=20):
            return self.fn(*super().get_json(url, params))
    cases["candles not a list"] = Shape(lambda st, d: (st, {**d, "candles": "x"}))
    cases["a bar not an object"] = Shape(lambda st, d: (st, {**d, "candles": [[1, 2, 3]]}))
    cases["a bar's time as text"] = Shape(lambda st, d: (st, {**d, "candles": [{**d["candles"][0], "openTimeMs": "60000"}]}))
    cases["empty page that says older bars exist"] = Shape(lambda st, d: (st, {**d, "candles": [], "hasOlder": True}))
    cases["unfinished bar inside"] = Shape(lambda st, d: (st, {**d, "candles": [dict(b, final=b["openTimeMs"] != 600000)
                                                                               for b in d["candles"]]}))
    cases["empty for a coin that traded"] = V3Http([])
    cases["a body that isn't JSON"] = Shape(lambda st, d: (200, None))
    for name, h in cases.items():
        d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        s = Store(pathlib.Path(d.name))
        assert _fetch(s, h, coin, "1m") is None, name
        s.flush()
        assert not list((pathlib.Path(d.name) / "candles").glob("*.gz")), name
        s.close()


def test_page_that_does_not_move_back_is_retried():
    class Stuck(V3Http):
        def get_json(self, url, params=None, timeout=20):
            st, d = super().get_json(url, {**params, "to": 54000 * 1000})   # ignores `to`: the same page again
            return st, d
    h = Stuck([[t, 1, 1, 1, 1] for t in range(0, 54001, 60)])
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    s = Store(pathlib.Path(d.name))
    assert _fetch(s, h, {"mint": "m", "created": 0.0, "trades_saved": 1}, "1m") is None and len(h.calls) == 2
    s.close()


def test_newest_unfinished_bar_dropped_and_quiet_coin_empty_is_ok():
    class Live(V3Http):
        def get_json(self, url, params=None, timeout=20):
            st, d = super().get_json(url, params)
            d["candles"][-1]["final"] = False                       # the still-open newest bar
            return st, d
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    s = Store(pathlib.Path(d.name))
    got = _fetch(s, Live([[t, 1, 1, 1, 1] for t in range(0, 601, 60)]), {"mint": "m", "created": 0.0, "trades_saved": 1}, "1m")
    assert [c[0] for c in got] == list(range(0, 541, 60))
    # an audit coin that never traded (no launch buy, not a candidate): an empty list is its real answer
    assert _fetch(s, V3Http([]), {"mint": "q", "created": 0.0, "sol_amount": 0}, "5m") == []
    assert _fetch(s, V3Http([]), {"mint": "q", "created": 0.0, "sol_amount": 0.5}, "5m") is None
    s.close()


def test_odd_answer_shapes_never_raise():
    class Boom:
        def get_json(self, url, params=None, timeout=20):
            raise RuntimeError("odd")
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    s = Store(pathlib.Path(d.name))
    assert _fetch(s, Boom(), {"mint": "m", "created": 0.0, "trades_saved": 1}, "5m") is None
    s.close()


def test_grade5m_fetches_missing_1m():
    """The 15 h fetch failed (28-29 Oct outage) or never ran: the 25.5 h job gets the 1-minute bars itself, so the grade
    is fine (coarse=0), not 5-minute only."""
    d, s = mk_at(30 * 3600, trades_saved=1)
    h = V3Http([[t, 1, 1, 1, 1] for t in range(0, 54001, 60)] + [[t, 1, 1, 1, 1] for t in range(0, 86401, 300)])

    class Split(V3Http):                                       # one list per resolution, like the real API
        def get_json(self, url, params=None, timeout=20):
            self.rows = one if params["res"] == "1m" else five
            return super().get_json(url, params)
    one = [[t, 1, 1, 1, 1] for t in range(0, 54001, 60)]
    five = [[t, 1, 1, 1, 1] for t in range(0, 86401, 300)]
    h = Split([])
    grade5m_job(s, h, "m")
    assert [c["res"] for c in h.calls] == ["1m"] * 4 + ["5m"]
    assert s.db.execute("SELECT COUNT(*) FROM grades WHERE coarse=0").fetchone()[0] == 6
    assert s.coin("m")["graded"] == 1 and s.get_candles1m("m") is None
    s.close()


def test_grade5m_missing_1m_failure_retries_without_5m_call():
    d, s = mk_at(30 * 3600, trades_saved=1)
    h = V3Http([], status=503)
    grade5m_job(s, h, "m")
    assert [c["res"] for c in h.calls] == ["1m"]               # no 5-minute call spent
    state, due = s.db.execute("SELECT state, due FROM checkpoints").fetchone()
    assert state == 0 and abs(due - (30 * 3600 + 1200)) < 1 and s.coin("m")["graded"] == 0
    s.close()


def test_grade5m_last_try_goes_coarse_without_1m():
    class FiveOnly(V3Http):                                    # 1m: a real refusal (404), not a passing one
        def get_json(self, url, params=None, timeout=20):
            return (404, None) if params["res"] == "1m" else super().get_json(url, params)
    d, s = mk_at(79.8 * 3600, trades_saved=1)                  # the next retry would be past the 80 h give-up
    grade5m_job(s, FiveOnly([[t, 1, 1, 1, 1] for t in range(0, 86401, 300)]), "m")
    assert s.db.execute("SELECT COUNT(*), MIN(coarse) FROM grades").fetchone()[0:2] == (6, 1)
    assert s.coin("m")["graded"] == 1
    s.close()


def test_grade5m_missing_1m_passing_failure_near_80h_is_retried_not_coarse():
    """30 Oct: the coarse 5-minute-only fallback is for a coin whose 1m list can't be had, not for a 429 moment."""
    for status in (429, 0, 503):
        now = 79.8 * 3600
        d, s = mk_at(now, trades_saved=1)
        h = V3Http([[t, 1, 1, 1, 1] for t in range(0, 86401, 300)], status=status)
        grade5m_job(s, h, "m")
        assert [c["res"] for c in h.calls] == ["1m"], status     # no 5-minute call, no coarse grade
        state, due = s.db.execute("SELECT state, due FROM checkpoints").fetchone()
        assert state == 0 and abs(due - (now + 1200)) < 1 and s.coin("m")["graded"] == 0
        assert s.db.execute("SELECT COUNT(*) FROM grades").fetchone()[0] == 0
        s.close()


def test_fetch_why_reports_the_reason_and_stays_optional():
    d, s = mk(trades_saved=1)
    why = []
    assert _fetch(s, V3Http([], status=429), s.coin("m"), "5m", why=why) is None and why == ["http 429"]
    why = []
    assert _fetch(s, V3Http([]), s.coin("m"), "5m", why=why) is None and why == ["empty for a coin that traded"]
    assert _fetch(s, V3Http([], status=429), s.coin("m"), "5m") is None     # the alert grader's call: no why
    s.close()


def test_candle_record_says_where_its_list_ends():
    """A late fetch stops at the cut (15 h / 25.5 h), not at its fetch time like the old list: the record says so, for
    readers that take 'fetched' as 'known up to' (the Discord self-tuner)."""
    d, s = mk_at(60 * 3600, trades_saved=1)
    s.put_candles1m("m", flat(range(0, 3601, 60)))
    grade5m_job(s, CandleHttp(range(0, 50 * 3600, 300)), "m")
    s.flush()
    rec = json.loads(next(gzip.open(next((pathlib.Path(d.name) / "candles").glob("*.gz")), "rt")))
    assert rec["until"] == 25.5 * 3600 and rec["candles"][-1][0] == 91800
    s.close()


if __name__ == "__main__": run(globals())
