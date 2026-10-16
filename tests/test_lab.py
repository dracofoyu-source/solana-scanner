import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import math
import pandas as pd
from tests._t import run
from tracker import lab
from tracker.synth import make_rows

DAY = 86400


def test_counted_filter():
    df = make_rows(seed=11, days=2, per_day=800)
    c = lab.counted(df)
    assert len(c) and set(c["meta_era"]) == {"v2"} and set(c["label_status"]) <= {"graded", "assumed_no"}
    assert (c["meta_weight"] >= 1).all()
    keep = (df["meta_era"] == "v2") & df["label_status"].isin(["graded", "assumed_no"]) & (df["meta_weight"] > 0)
    assert len(c) == int(keep.sum())


def test_cuts_split_by_launch_time():
    c = lab.counted(make_rows(seed=12, days=10, per_day=1500))
    k = lab.cuts(c)
    (t0, t1), (a0, a1), (b0, b1) = k["learn"], k["checkA"], k["checkB"]
    span = b1 - t0
    assert abs(span - 10 * DAY) < 600 and t1 == a0 and a1 == b0 and b1 == c["created"].max() + 1
    assert math.isclose(t1 - t0, 0.6 * span) and math.isclose(a1 - a0, 0.2 * span) and math.isclose(b1 - b0, 0.2 * span)
    parts = [lab.period(c, k[p]) for p in ("learn", "checkA", "checkB")]
    assert sum(map(len, parts)) == len(c) and not set(parts[0].index) & set(parts[1].index)
    assert math.isclose(lab.span_days(c), (c["created"].max() - c["created"].min()) / DAY)


def test_base_rate_weighted():
    rows = pd.DataFrame({"meta_weight": [10] + [1] * 10, "runner": [1] + [0] * 10})
    assert lab.base_rate(rows) == 0.5
    assert lab.base_rate(rows.iloc[0:0]) is None


def test_groups():
    c = lab.counted(make_rows(seed=13, days=1, per_day=600))
    assert (lab.group(c, "trade")["busy_by_t"] == 1).all() and len(lab.group(c, "all")) == len(c)


def rows_with(clue, values, weights=None, runner=None, **extra):
    n = len(values)
    d = {clue: values, "meta_weight": weights or [1] * n, "runner": runner or [0] * n, "label_status": ["graded"] * n,
         "moment": [2] * n, "mins_to_10x": [30.0] * n, "meta_entry_sol": [3e-8] * n, "meta_p24_x": [0.5] * n,
         "meta_migrated_s": [float("nan")] * n, "meta_sol_usd": [150.0] * n}
    d.update(extra)
    return pd.DataFrame(d)


def m(alerts_raw=40, hit=0.1, pnl=10.0):
    return {"alerts_raw": alerts_raw, "hit": hit, "pnl_usd": pnl}


def test_threshold_weighted_quantile():
    hi = lab.Idea("Hx", "n_buyers", "high", "trade")
    r = rows_with("n_buyers", list(range(1, 101)))
    assert lab.fit_threshold(r, hi, 0.05) == 96
    r2 = rows_with("n_buyers", list(range(1, 101)), weights=[1] * 99 + [10])
    assert lab.fit_threshold(r2, hi, 0.05) == 100
    assert lab.alert_mask(r, hi, 96).sum() == 5


def test_ties_report_true_share():
    lo = lab.Idea("H7a", "snipers_2s", "low", "trade")
    r = rows_with("snipers_2s", [0] * 900 + list(range(1, 101)))
    thr = lab.fit_threshold(r, lo, 0.01)
    assert thr == 0
    a = lab.metrics(r, lab.alert_mask(r, lo, thr))
    assert a["share"] >= 0.9 and a == lab.metrics(r, lab.alert_mask(r, lo, thr))


def test_all_missing_clue_reports_no_data():
    idea = lab.Idea("H9", "proven_buyers", "ge1", "trade")
    r = rows_with("proven_buyers", [float("nan")] * 50)
    assert lab.fit_threshold(r, idea, 0.01) is None
    mm = lab.metrics(r, lab.alert_mask(r, idea, None))
    assert lab.verdict(mm, mm, threshold=None) == "no data" and not lab.passes(mm, mm)


def test_empty_period_fails_cleanly():
    r = rows_with("n_buyers", []).astype({"n_buyers": float})
    mm = lab.metrics(r, pd.Series([], dtype=bool))
    assert mm["alerts_raw"] == 0 and mm["hit"] is None and mm["pnl_usd"] == 0 and mm["base"] is None
    assert not lab.passes(mm, mm) and lab.verdict(mm, mm) == "too few alerts"


def test_one_heavy_runner_is_lottery():
    r = rows_with("n_buyers", list(range(30)), weights=[1] * 29 + [10], runner=[0] * 29 + [1])
    mm = lab.metrics(r, pd.Series([True] * 30))
    assert mm["alerts_raw"] == 30 and mm["hit"] >= 0.05 and mm["pnl_usd"] > 0 and mm["lottery"]


def test_bar_rules():
    assert lab.passes(m(30, 0.05, 0.0), m(30, 0.05, 0.0))
    assert not lab.passes(m(29), m()) and not lab.passes(m(hit=0.049), m()) and not lab.passes(m(), m(pnl=-0.01))
    assert lab.verdict(m(29), m()) == "too few alerts" and lab.verdict(m(hit=0.049), m()) == "fail"
    assert lab.verdict(m(), m()) == "pass" and lab.verdict(m(29, hit=0.01), m()) == "fail"


def test_registered_ideas():
    ids = [i.id for i in lab.IDEAS]
    assert len(ids) == len(set(ids)) == 20 and lab.CUTOFFS == (0.01, 0.001, 0.05)
    assert {i.group for i in lab.IDEAS if i.id[:3] in ("H1", "H2a", "H3", "H5", "H9")} <= {"trade"}
    assert all(i.group == "all" for i in lab.IDEAS if i.id.startswith(("H10", "H11", "H12")))
    assert len(lab.tries()) == (10 * 3 + 9) * 3                      # rank ideas x 3 cut-offs + the others, x 3 moments


def _split_synth(seed, days, per_day, moment=2):
    c = lab.counted(make_rows(seed=seed, days=days, per_day=per_day))
    c = c[c["moment"] == moment]
    k = lab.cuts(c)
    return lab.period(c, k["learn"]), lab.period(c, k["checkA"])


def test_models_find_planted_signal():
    learn, check_a = _split_synth(1, 12, 6000)
    models = lab.fit_models(learn)
    group_a = lab.group(check_a, "trade")
    base = lab.base_rate(group_a[group_a["meta_trades_ok"] == 1])
    for name in ("lr", "gb"):
        assert not isinstance(models[name], str), models[name]
        idea = lab.Idea(f"H13{name}", "score", "high", "trade")
        thr = lab.fit_threshold(learn.assign(score=lab.model_scores(models[name], learn)), idea, 0.05)
        scored = check_a.assign(score=lab.model_scores(models[name], check_a))
        mm = lab.metrics(scored, lab.alert_mask(scored, idea, thr))
        assert mm["hit"] >= (3 if name == "gb" else 2) * base, (name, mm["hit"], base)   # a line can't follow a step


def test_single_class_not_trainable():
    learn, _ = _split_synth(2, 2, 400)
    models = lab.fit_models(learn.assign(runner=0))
    assert all(isinstance(v, str) and v.startswith("not trainable") for v in models.values()), models


def test_models_never_see_missing_trade_clue_rows():
    learn, check_a = _split_synth(1, 4, 3000)
    models = lab.fit_models(learn)
    s = lab.model_scores(models["lr"], check_a)
    outside = (check_a["meta_trades_ok"] != 1) | (check_a["busy_by_t"] != 1)
    assert s[outside].isna().all() and s[~outside].notna().all() and outside.any()


def test_pick_on_a():
    assert lab.pick_on_a({"hit": 0.1, "pnl_usd": 5}, {"hit": 0.2, "pnl_usd": -9}) == "gb"
    assert lab.pick_on_a({"hit": 0.1, "pnl_usd": 5}, {"hit": 0.1, "pnl_usd": 4}) == "lr"
    assert lab.pick_on_a({"hit": None, "pnl_usd": 0}, {"hit": 0.01, "pnl_usd": -1}) == "gb"


if __name__ == "__main__": run(globals())
