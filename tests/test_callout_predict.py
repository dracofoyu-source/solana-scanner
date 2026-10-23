import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "research" / "callout_predict"))
import math
from tests._t import run
import cp
from tracker.config import LAUNCH_PRICE

T0 = 1792195200.0                                        # 2026-10-17 00:00 UTC: a coin's launch
POST = T0 + 6 * 60 + 30                                  # posted at minute 6.5


def flat1m(start, minutes, price=1.0):
    return [(start + 60 * i, price, price, price, price) for i in range(minutes)]


def flat5m(start, n, price=1.0):
    return [(start + 300 * i, price, price, price, price) for i in range(n)]


def lists(c1m, c5m, f1=T0 + 15 * 3600, f5=T0 + 24.5 * 3600):
    return (f1, c1m) if c1m is not None else None, (f5, c5m) if c5m is not None else None


def setat(candles, ts, o, h, l, c):
    return [(x[0], o, h, l, c) if x[0] == ts else x for x in candles]


# ---------------------------------------------------------------- which posts count

def test_first_posts_keeps_25k_and_drops_repeats_within_24h():
    posts = [{"mint": "A", "posted": 100.0, "ref_mc": 30000}, {"mint": "A", "posted": 100.0 + 3600, "ref_mc": 50000},
             {"mint": "A", "posted": 100.0 + 86400 + 5, "ref_mc": 40000}, {"mint": "B", "posted": 200.0, "ref_mc": 24999},
             {"mint": "C", "posted": 300.0, "ref_mc": None}]
    kept, why = cp.first_posts(posts)
    assert [(p["mint"], p["posted"]) for p in kept] == [("A", 100.0), ("A", 100.0 + 86400 + 5)]
    assert why == {"under $25K": 2, "repeat within 24 h": 1}


def test_reference_is_close_of_last_candle_ended_before_post():
    c1m = flat1m(T0, 60)
    c1m = setat(c1m, T0 + 300, 2.0, 2.0, 2.0, 2.0)      # minute 5 ends at 6:00 (before the post at 6:30): the ref
    c1m = setat(c1m, T0 + 360, 9.0, 9.0, 9.0, 9.0)      # minute 6 is still open at the post: never the ref
    c1, c5 = lists(c1m, None)
    assert cp.reference(c1, c5, POST) == (2.0, T0 + 360)


def test_reference_falls_back_to_5m_and_needs_a_fetch_after_the_post():
    c1, c5 = lists(None, flat5m(T0, 300, 3.0))
    assert cp.reference(c1, c5, POST) == (3.0, T0 + 300)   # 5-min candle 0:00-5:00 is the last one ended
    c1, c5 = lists(flat1m(T0, 60), None, f1=POST - 1)       # fetched before the post: it can't say the price then
    assert cp.reference(c1, c5, POST) is None
    c1, c5 = lists(flat1m(T0 + 600, 60), None)              # first candle starts after the post
    assert cp.reference(c1, c5, POST) is None


def test_coverage_needs_23_hours_after_the_post():
    c1, c5 = lists(flat1m(T0, 60), None)                     # 1-minute list only, fetched at 15 h
    assert not cp.covered(c1, c5, POST)
    c1, c5 = lists(flat1m(T0, 60), flat5m(T0, 300))          # 5-minute list fetched at 24.5 h
    assert cp.covered(c1, c5, POST)
    c1, c5 = lists(None, flat5m(T0, 300), f5=POST + 22.9 * 3600)
    assert not cp.covered(c1, c5, POST)


# ---------------------------------------------------------------- labels

def label(c1m, c5m, **kw):
    c1, c5 = lists(c1m, c5m)
    ref, ref_end = cp.reference(c1, c5, POST)
    return cp.outcome(cp.window(c1, c5, POST, ref_end), ref, **kw)


def test_one_spike_candle_is_not_a_top_but_two_in_a_row_are():
    c1m = flat1m(T0, 900)
    c1m = setat(c1m, T0 + 1200, 1.0, 30.0, 1.0, 1.0)        # one dust candle: high 30x, open/close 1
    o = label(c1m, None)
    assert o["top_x"] == 1.0 and o["single_x"] == 30.0
    c1m = setat(c1m, T0 + 1800, 2.5, 2.6, 2.4, 2.5)
    c1m = setat(c1m, T0 + 1860, 2.5, 2.7, 2.4, 2.5)
    o = label(c1m, None)
    assert abs(o["top_x"] - 2.6) < 1e-9                    # held = min of the two tops


def test_wick_cap_counts_a_top_at_most_3x_open_close():
    c1m = flat1m(T0, 900)
    for ts in (T0 + 1200, T0 + 1260):
        c1m = setat(c1m, ts, 1.0, 40.0, 1.0, 1.0)            # two candles in a row, both wicks 40x
    assert label(c1m, None)["top_x"] == 3.0


def test_mirror_low_and_dump_first():
    base = flat1m(T0, 900)
    one = setat(base, T0 + 1200, 1.0, 1.0, 0.01, 1.0)        # one dust low: no dump
    assert label(one, None)["dump"] == 0 and label(one, None)["first"] == "neither"
    two = setat(setat(base, T0 + 1200, 0.45, 0.45, 0.40, 0.45), T0 + 1260, 0.45, 0.45, 0.40, 0.45)
    o = label(two, None)
    assert o["dump"] == 1 and o["first"] == "down" and abs(o["dip_x"] - 0.40) < 1e-9
    up_first = setat(setat(two, T0 + 900, 1.6, 1.6, 1.6, 1.6), T0 + 960, 1.6, 1.6, 1.6, 1.6)
    assert label(up_first, None)["dump"] == 0 and label(up_first, None)["first"] == "up"
    both = setat(setat(base, T0 + 1200, 0.45, 1.6, 0.4, 1.6), T0 + 1260, 1.6, 1.6, 0.4, 0.45)
    assert label(both, None)["first"] == "both" and label(both, None)["dump"] == 0


def test_the_5m_candle_over_the_last_1m_candles_is_not_a_second_candle():
    c1m = flat1m(T0, 898)                                     # 1-minute list ends at 14:58
    c1m = setat(c1m, T0 + 897 * 60, 4.0, 4.0, 4.0, 4.0)     # its last candle (14:57) at 4x
    c5m = flat5m(T0, 300)
    c5m = setat(c5m, T0 + 895 * 60, 4.0, 4.0, 4.0, 4.0)     # the 5-minute candle 14:55-15:00: the same trading
    assert label(c1m, c5m)["top_x"] == 1.0
    c5m = setat(c5m, T0 + 900 * 60, 4.0, 4.0, 4.0, 4.0)     # the next 5-minute candle really holds it
    assert label(c1m, c5m)["top_x"] == 4.0


def test_window_ends_24_hours_after_the_post():
    c5m = flat5m(T0, 300)
    late = POST + 24 * 3600 + 60
    c5m = [(x[0], 9.0, 9.0, 9.0, 9.0) if x[0] >= late else x for x in c5m]
    assert label(None, c5m)["top_x"] == 1.0


def test_labels_and_nonstandard_curve():
    c1m = flat1m(T0, 900)
    c1m = setat(setat(c1m, T0 + 1200, 6.0, 6.0, 6.0, 6.0), T0 + 1260, 6.0, 6.0, 6.0, 6.0)
    y = cp.labels({"top_x": 6.0, "dump": 0}, nonstd=False)
    assert (y["y2"], y["y5"], y["y10"], y["ydump"], y["top_x"]) == (1, 1, 0, 0, 6.0)
    y = cp.labels({"top_x": 6.0, "dump": 1}, nonstd=True)
    assert (y["y2"], y["y5"], y["y10"], y["ydump"], y["top_x"]) == (0, 0, 0, 1, 1.0)
    low = [(x[0], 0.02 * LAUNCH_PRICE, 0.02 * LAUNCH_PRICE, 0.02 * LAUNCH_PRICE, 0.02 * LAUNCH_PRICE)
           for x in flat1m(T0, 60)]
    assert cp.is_nonstandard({"created": T0, "migrated": None}, *lists(low, None))
    assert not cp.is_nonstandard({"created": T0, "migrated": None}, *lists(c1m, None))


# ---------------------------------------------------------------- inputs (no look-ahead)

def pair(dex, h1vol, **kw):
    return {"dex": dex, "vol": {"h1": h1vol}, **kw}


def test_snapshot_pick_has_no_look_ahead_and_prefers_the_pool():
    snaps = [(POST - 2000, [pair("pumpswap", 9)]),              # too old (> 30 min)
             (POST - 60, [pair("pumpfun", 500), pair("pumpswap", 5)]),
             (POST + 5, [pair("pumpswap", 999)])]               # after the post: never used
    assert cp.snapshot(snaps, POST) == pair("pumpswap", 5)
    assert cp.snapshot(snaps[:1], POST) is None
    assert cp.snapshot([], POST) is None


def test_inputs():
    post = {"posted": POST, "ref_mc": 50000}
    coin = {"created": T0, "migrated": POST - 10}
    p = {"dex": "pumpswap", "chg": {"h1": 100, "m5": -99.5}, "vol": {"h1": 50000}, "liq": 150000,
         "tx": {"m5": {"buys": 30, "sells": 10}}, "soc": ["x", "tg"], "web": 1}
    x = cp.inputs(post, coin, p)
    assert abs(x["x_mc"] - math.log10(50000)) < 1e-12 and abs(x["x_age"] - math.log10(6.5)) < 1e-12
    assert x["x_grad"] == 1 and abs(x["x_h1"] - math.log10(2)) < 1e-12 and abs(x["x_m5"] - math.log10(0.01)) < 1e-12
    assert abs(x["x_vol"] - math.log10(2)) < 1e-12 and x["x_liq"] == 2 and x["x_buy"] == 0.75
    assert abs(x["x_tx"] - math.log10(41)) < 1e-12 and x["x_soc"] == 2 and x["x_web"] == 1
    x = cp.inputs(post, {"created": POST - 10, "migrated": POST + 10}, None)
    assert x["x_age"] == math.log10(0.5) and x["x_grad"] == 0
    assert all(x[k] is None for k in cp.SNAP_INPUTS)


def test_design_fills_learn_median_and_flags_only_learn_gaps():
    learn = [{"a": 1.0, "b": 5.0}, {"a": None, "b": 7.0}, {"a": 3.0, "b": 9.0}]
    d = cp.Design(learn, cols=("a", "b"))
    assert d.columns == ["a", "b", "a missing"]
    assert d.matrix([{"a": None, "b": None}]).tolist() == [[2.0, 7.0, 1.0]]


# ---------------------------------------------------------------- contenders

def test_table_shrinks_small_cells_to_the_average():
    rows = [{"mc": 30000, "age_min": 3}] * 10 + [{"mc": 90000, "age_min": 20}] * 30
    y = [1] * 10 + [0] * 30
    t = cp.Table().fit(rows, y)
    avg = 10 / 40
    p = t.predict([{"mc": 30000, "age_min": 3}, {"mc": 90000, "age_min": 20}, {"mc": 50000, "age_min": 10}])
    assert abs(p[0] - (10 + 20 * avg) / 30) < 1e-12 and abs(p[1] - (0 + 20 * avg) / 50) < 1e-12
    assert abs(p[2] - avg) < 1e-12                          # an empty cell = the average


def test_rare_labels_use_the_baseline():
    rows = [{"mc": 30000, "age_min": 3, **{k: 0.0 for k in cp.INPUTS}} for _ in range(50)]
    y = [1] * 4 + [0] * 46
    for model in (cp.Table(), cp.Logit()):
        assert model.fit(rows, y).predict(rows[:2]) == [4 / 50, 4 / 50]


# ---------------------------------------------------------------- the bar

def test_brier_and_skill():
    assert cp.brier([0.5, 0.5], [1, 0]) == 0.25
    assert cp.skill([1.0, 0.0], [0.5, 0.5], [1, 0]) == 1.0
    assert cp.skill([0.5, 0.5], [0.5, 0.5], [1, 0]) == 0.0


def test_skill_bound_resamples_by_coin_and_repeats():
    p, base, y = [0.9, 0.1, 0.8, 0.2] * 10, [0.5] * 40, [1, 0, 1, 0] * 10
    mints = [f"m{i // 2}" for i in range(40)]
    a, b = cp.skill_bound(p, base, y, mints), cp.skill_bound(p, base, y, mints)
    assert a == b and 0 < a <= cp.skill(p, base, y)


def test_calibration_judges_groups_of_30_or_more():
    n = 200
    p = [0.1] * 40 + [0.3] * 40 + [0.5] * 40 + [0.7] * 40 + [0.9] * 40
    y = [1] * 4 + [0] * 36 + [1] * 12 + [0] * 28 + [1] * 20 + [0] * 20 + [1] * 28 + [0] * 12 + [1] * 36 + [0] * 4
    ok, rows = cp.calibration(p, y, list(range(n)))
    assert ok and len(rows) == 5 and all(r["judged"] for r in rows)
    y_bad = [0] * 160 + [1] * 40                            # says 10-70% where nothing happens
    assert not cp.calibration(p, y_bad, list(range(n)))[0]
    assert not cp.calibration(p[:100], y[:100], list(range(100)))[0]   # groups of 20: none judged


def test_separation_needs_both_halves():
    t = list(range(80))
    p = [i % 4 / 4 for i in range(80)]                       # 0, .25, .5, .75 repeating
    y = [1 if i % 4 == 3 else 0 for i in range(80)]          # only the best-rated posts win
    ok, rows = cp.separation(p, y, t)
    assert ok and [r["top"] for r in rows] == [1.0, 1.0] and [r["bottom"] for r in rows] == [0.0, 0.0]
    y2 = y[:40] + [1 if i % 4 == 0 else 0 for i in range(40, 80)]   # newer half: the worst-rated win
    assert not cp.separation(p, y2, t)[0]


def test_split_is_two_thirds_by_time():
    rows = [{"t": t} for t in (5, 1, 4, 2, 3, 6)]
    learn, test = cp.split(rows)
    assert [r["t"] for r in learn] == [1, 2, 3, 4] and [r["t"] for r in test] == [5, 6]


def test_range_cover():
    assert cp.range_cover([1.0, 2.0, 5.0, 0.5], [(0.9, 1.5)] * 4) == 0.25


run(globals())
