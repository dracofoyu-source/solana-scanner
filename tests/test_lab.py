import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import json
import math
import tempfile
import pandas as pd
from tests._t import run
from tracker import lab
from tracker.synth import make_rows, write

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


def m(alerts_raw=40, hit=0.1, pnl=10.0, luck_p=0.001, runners_raw=5):
    return {"alerts_raw": alerts_raw, "hit": hit, "pnl_usd": pnl, "luck_p": luck_p, "runners_raw": runners_raw}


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
    assert lab.verdict(m(), m()) == "pass" and lab.verdict(m(29, hit=0.01), m()) == "too few alerts"
    assert not lab.passes(m(runners_raw=2), m()) and lab.verdict(m(runners_raw=2), m()) == "too few winning coins"
    assert lab.passes(m(runners_raw=3), m(runners_raw=3))
    assert lab.verdict(m(25), m(200, luck_p=0.3)) == "could be luck"           # a big period that looks like luck
    assert lab.verdict(m(25), m(hit=0.01)) == "fail" and lab.verdict(m(25), m()) == "too few alerts"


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


def test_gb_runs_all_registered_rounds():
    learn, _ = _split_synth(1, 4, 3000)
    assert lab.fit_models(learn)["gb"].early_stopping is False


def test_real_check_writes_shared_past_alerts():
    d, root = _lab_dir()
    ds = _synth_file(root, seed=26, days=8, per_day=1200)              # 8 days: a real-mode learn is allowed
    res = lab.check(root / "lab", lab.learn(ds, root / "lab"))
    shared = root / "lab" / "past_alerts.csv"
    assert shared.exists() and shared.read_text() == pathlib.Path(res["past_alerts"]).read_text()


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


def _lab_dir():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    return d, pathlib.Path(d.name)


def _synth_file(root, name="ds.csv.gz", **kw):
    path = root / name
    write(make_rows(**kw), path)
    return path


def test_demo_end_to_end():
    d, root = _lab_dir()
    ds = _synth_file(root, seed=3, days=12, per_day=6000)
    fid = lab.learn(ds, root / "lab", synthetic=True)
    res = lab.check(root / "lab", fid)
    by_id = {r["try"]: r for r in res["results"]}
    assert by_id["H1@T2/5%"]["verdict"] == "pass" and not by_id["H1@T2/5%"]["checkA"]["lottery"]
    assert all(r["verdict"] != "pass" for t, r in by_id.items() if t.startswith("H3@"))
    unplanted = [t for t in res["passed"] if not t.startswith(("H1@", "H13"))]
    assert len(unplanted) <= 1, unplanted                              # nothing else was planted: passes there are luck
    pa = pd.read_csv(res["past_alerts"])
    assert list(pa.columns) == ["mint", "moment_min", "alert_ts", "score", "above_bar", "tracker_period", "model_version", "weight"]
    passed = {t for t, r in by_id.items() if r["verdict"] == "pass"}
    assert {v.split(":", 1)[1] for v in pa["model_version"]} == passed
    assert set(pa["tracker_period"]) == {"learn", "checkA", "checkB"} and pa["above_bar"].isin([0, 1]).all()
    report = pathlib.Path(res["report"]).read_text(encoding="utf-8")
    line = next(l for l in report.splitlines() if l.startswith("| H1@T2/5% "))
    assert "of coins" in line and "weighted" in line and "3+ winning coins" in report
    assert by_id["H13gb@T2/1%"]["checkA"]["alerts_raw"] > 0                    # cut set on scores it didn't train on
    fr = json.loads((root / "lab" / fid / "freeze.json").read_text())
    assert all(t["learn_rows"] == "held-out" for t in fr["tries"] if t["try"].startswith("H13"))
    assert "weight" in pa.columns and set(pa["weight"]) <= {1, 10}
    assert not (root / "lab" / "past_alerts.csv").exists()                      # made-up runs never touch the real file


def test_learn_never_reads_check_rows():
    d, root = _lab_dir()
    df = make_rows(seed=21, days=8, per_day=1500)
    k = lab.cuts(lab.counted(df))
    write(df, root / "a.csv.gz")
    late = df["created"] >= k["learn"][1]
    write(df.assign(runner=df["runner"].where(~late, 1 - df["runner"].fillna(0))), root / "b.csv.gz")
    fa, fb = lab.learn(root / "a.csv.gz", root / "lab", synthetic=True), lab.learn(root / "b.csv.gz", root / "lab", synthetic=True)
    strip = lambda f: {k: v for k, v in json.loads((root / "lab" / f / "freeze.json").read_text()).items()   # noqa: E731
                       if k not in ("created", "dataset_sha256", "dataset_path")}
    assert strip(fa) == strip(fb)


def test_check_refuses_without_or_after_change():
    d, root = _lab_dir()
    ds = _synth_file(root, seed=22, days=8, per_day=1200)
    try:
        lab.check(root / "lab", "no-such-freeze")
        raise AssertionError("checked without a freeze")
    except lab.FreezeMismatch:
        pass
    fid = lab.learn(ds, root / "lab", synthetic=True)
    real = lab.clue_code_sha256
    try:
        lab.clue_code_sha256 = lambda: "0" * 64                      # features / context / dataset edited after the freeze
        try:
            lab.check(root / "lab", fid)
            raise AssertionError("checked after a clue-code change")
        except lab.FreezeMismatch as e:
            assert "clue code" in str(e)
    finally:
        lab.clue_code_sha256 = real
    _synth_file(root, seed=99, days=8, per_day=1200)                 # the dataset file changes after the freeze
    try:
        lab.check(root / "lab", fid)
        raise AssertionError("checked after a dataset change")
    except lab.FreezeMismatch as e:
        assert "dataset" in str(e)


def test_check_refuses_changed_rules_models_or_freeze():
    d, root = _lab_dir()
    ds = _synth_file(root, seed=25, days=8, per_day=1200)
    fid = lab.learn(ds, root / "lab", synthetic=True)
    real = lab.rules_sha256
    try:
        lab.rules_sha256 = lambda: "f" * 64                          # lab.py / money.py edited after the freeze
        try:
            lab.check(root / "lab", fid)
            raise AssertionError("checked after a rules change")
        except lab.FreezeMismatch as e:
            assert "rules" in str(e)
    finally:
        lab.rules_sha256 = real
    fj = root / "lab" / fid / "freeze.json"
    good = fj.read_text()
    fj.write_text(good.replace('"threshold": ', '"threshold":  ', 1))   # any edit to the frozen file
    try:
        lab.check(root / "lab", fid)
        raise AssertionError("checked an edited freeze")
    except lab.FreezeMismatch as e:
        assert "freeze file" in str(e)
    fj.write_text(good)
    model = next((root / "lab" / fid).glob("model_*.joblib"))
    model.write_bytes(model.read_bytes() + b"x")
    try:
        lab.check(root / "lab", fid)
        raise AssertionError("checked with a changed model file")
    except lab.FreezeMismatch as e:
        assert "model" in str(e)


def test_real_data_guard():
    d, root = _lab_dir()
    ds = _synth_file(root, seed=23, days=5, per_day=800)
    try:
        lab.learn(ds, root / "lab")
        raise AssertionError("learned on 5 days of real-mode data")
    except lab.NotEnoughData as e:
        assert "7 days" in str(e)


def test_candle_pace_settings_are_not_clue_settings():
    """30 Oct candle pace fix: the new grader / budget settings must not move the clue fingerprint (frozen at
    88b9e838.. since 19 Oct): they aren't CLUE_CONSTANTS, and changing them leaves clue_code_sha256 the same."""
    from tracker import config
    assert "GRADE_RETRY_CAP_H" not in lab.CLUE_CONSTANTS and "PUMP_CANDLE_PER_MIN" not in lab.CLUE_CONSTANTS
    before = lab.clue_code_sha256()
    old = config.GRADE_RETRY_CAP_H, config.PUMP_CANDLE_PER_MIN
    try:
        config.GRADE_RETRY_CAP_H, config.PUMP_CANDLE_PER_MIN = 999, 1
        assert lab.clue_code_sha256() == before
    finally:
        config.GRADE_RETRY_CAP_H, config.PUMP_CANDLE_PER_MIN = old


def test_looks_are_logged():
    d, root = _lab_dir()
    ds = _synth_file(root, seed=24, days=8, per_day=1200)
    f1, f2 = lab.learn(ds, root / "lab", synthetic=True), lab.learn(ds, root / "lab", synthetic=True)
    lab.check(root / "lab", f1)
    lab.check(root / "lab", f1)                                       # the same freeze again is not a new look
    r2 = lab.check(root / "lab", f2)
    assert r2["checked_before"] == 1
    assert "freezes checked before this one: 1" in pathlib.Path(r2["report"]).read_text(encoding="utf-8")


def test_luck_check():
    base = rows_with("n_buyers", list(range(1000)), runner=[1] * 30 + [0] * 970)          # 3% base rate
    idea = lab.Idea("Hx", "n_buyers", "low", "trade")
    lucky = lab.metrics(base, lab.alert_mask(base, idea, 99))     # 100 alerts, 30 runners: far above 3%
    assert lucky["luck_p"] < 0.001
    meh = rows_with("n_buyers", list(range(1000)), runner=[0, 1] * 3 + [0] * 94 + [1] * 27 + [0] * 873)   # 3% everywhere
    m2 = lab.metrics(meh, lab.alert_mask(meh, idea, 99))
    assert m2["luck_p"] > 0.05
    assert lab.verdict({**m(), "luck_p": 0.2}, {**m(), "luck_p": 0.01}) == "could be luck"
    assert not lab.passes({**m(), "luck_p": 0.2}, {**m(), "luck_p": 0.01})
    assert lab.passes({**m(), "luck_p": 0.01}, {**m(), "luck_p": 0.04})
    heavy = rows_with("n_buyers", list(range(1000)), weights=[10] + [1] * 999, runner=[1] + [0] * 968 + [1] * 31)
    hm = lab.metrics(heavy, lab.alert_mask(heavy, idea, 29))        # 30 alerts: one weight-10 runner, 29 losers
    assert 0.02 < hm["luck_p"] < 0.06 and hm["runners_raw"] == 1    # exact: one coin can't be 10 independent runners
    assert not lab.passes(hm, hm)


def test_no_signal_rarely_passes():
    d, root = _lab_dir()
    write(make_rows(seed=31, days=12, per_day=6000, plants={}), root / "flat.csv.gz")
    res = lab.check(root / "lab", lab.learn(root / "flat.csv.gz", root / "lab", synthetic=True))
    assert len(res["passed"]) <= 1, res["passed"]                     # 135 tries, nothing planted


if __name__ == "__main__": run(globals())
