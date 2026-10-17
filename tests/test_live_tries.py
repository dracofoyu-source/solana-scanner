import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import json
import tempfile
import numpy as np
import pandas as pd
from tests._t import run
from tracker import lab
from tracker.dataset import CLUE_COLUMNS
from tracker.live_tries import CLUE_WORDS, REASONS, LiveTries, choose, lr_top_clues, verify_freeze
from tracker.synth import make_rows, write

_SMALL = {}


def small_freeze():
    """A small made-up-coins freeze (fast); its check event is written by hand per test to pick 'passed' tries."""
    if not _SMALL:
        d = pathlib.Path(tempfile.mkdtemp())
        ds = d / "ds.csv.gz"
        write(make_rows(seed=1, days=8, per_day=400), ds)
        _SMALL["src"] = d
        _SMALL["fid"] = lab.learn(ds, d, synthetic=True)
    d = pathlib.Path(tempfile.mkdtemp())                     # a fresh copy per test (tests edit files)
    import shutil
    shutil.copytree(_SMALL["src"], d, dirs_exist_ok=True)
    return d, _SMALL["fid"]


def passed(d, fid, tries):
    lab._log(d, event="check", freeze=fid, passed=list(tries))


def _raises(fn, text):
    try:
        fn()
    except lab.FreezeMismatch as e:
        assert text in str(e), str(e)
        return
    raise AssertionError("no FreezeMismatch")


def test_nothing_chosen_means_no_alerts():
    d, fid = small_freeze()
    lt = LiveTries.load(d)
    assert lt.status == "none" and "Nothing has passed the bar yet" in lt.message and lt.evaluate([{"moment": 2}]) == ([], {})


def test_free_mode_runs_only_what_is_on_time():
    d, fid = small_freeze()
    passed(d, fid, ["H10a@T2", "H5@T2/1%", "H5@T10/1%"])
    choose(d, fid, allow_synthetic=True)
    lt = LiveTries.load(d, allow_synthetic=True)
    assert lt.status == "live" and [t.try_id for t in lt.tries] == ["H10a@T2", "H5@T10/1%"]
    assert [tid for tid, _ in lt.not_live] == ["H5@T2/1%"] and "trade feed" in lt.not_live[0][1]
    feed = LiveTries.load(d, trade_feed=True, allow_synthetic=True)
    assert [t.try_id for t in feed.tries] == ["H10a@T2", "H5@T2/1%", "H5@T10/1%"]
    passed(d, fid, ["H5@T2/1%"])
    choose(d, fid, allow_synthetic=True)
    only = LiveTries.load(d, allow_synthetic=True)
    assert only.status == "not_live" and not only.tries


def test_refusals():
    d, fid = small_freeze()
    _raises(lambda: verify_freeze(d, fid), "made-up coins")
    _raises(lambda: verify_freeze(d, fid, allow_synthetic=True), "never checked")
    passed(d, fid, ["H10a@T2"])
    _raises(lambda: choose(d, fid, ["H11a@T2"], allow_synthetic=True), "did not pass")
    choose(d, fid, ["H10a@T2"], allow_synthetic=True)
    assert LiveTries.load(d, allow_synthetic=True).status == "live"
    assert LiveTries.load(d).status == "refused"                                   # made-up coins never go live
    real = lab.clue_code_sha256
    lab.clue_code_sha256 = lambda: "0" * 64                     # the code on disk changed under a running tracker
    try:
        lt = LiveTries.load(d, allow_synthetic=True)
        assert lt.status == "refused" and "restart" in lt.message and lt.tries == []
    finally:
        lab.clue_code_sha256 = real
    fj = d / fid / "freeze.json"
    fj.write_text(fj.read_text(encoding="utf-8").replace('"threshold": ', '"threshold":  ', 1), encoding="utf-8")
    assert "changed after learn" in LiveTries.load(d, allow_synthetic=True).message
    (d / "live.json").write_text("{broken", encoding="utf-8")
    assert LiveTries.load(d, allow_synthetic=True).status == "refused"


def _refused_when(d, patch, text):
    import tracker.live_tries as LT
    undo = patch(LT)
    try:
        lt = LiveTries.load(d, allow_synthetic=True)
        assert lt.status == "refused" and text in lt.message and not lt.tries, lt.message
    finally:
        undo()


def test_every_fingerprint_is_checked():
    """Running code that isn't the freeze's (clue code / rules), live code not the chosen one, other library
    versions, a missing learn event or a half-written log line: no alerts, and a reason."""
    d, fid = small_freeze()
    passed(d, fid, ["H10a@T2"])
    choose(d, fid, ["H10a@T2"], allow_synthetic=True)
    assert LiveTries.load(d, allow_synthetic=True).status == "live"

    def started_on(key, fn):                                       # as if the tracker started on other code
        def patch(LT):
            old_run, old_fn = dict(LT.RUNNING), getattr(lab, fn)
            LT.RUNNING[key] = "1" * 64
            setattr(lab, fn, lambda: "1" * 64)
            return lambda: (LT.RUNNING.update(old_run), setattr(lab, fn, old_fn))
        return patch
    _refused_when(d, started_on("clue", "clue_code_sha256"), "clue code")
    _refused_when(d, started_on("rules", "rules_sha256"), "test rules")

    def live_code(LT):
        old = dict(LT.RUNNING)
        LT.RUNNING["live"] = "2" * 64
        return lambda: LT.RUNNING.update(old)
    _refused_when(d, live_code, "live code")

    def versions(LT):
        old = lab.library_versions
        lab.library_versions = lambda: {**old(), "scikit-learn": "0.0"}
        return lambda: setattr(lab, "library_versions", old)
    _refused_when(d, versions, "libraries")
    log = d / "lab_log.jsonl"
    good = log.read_text(encoding="utf-8")
    log.write_text(good + '{"event": "che', encoding="utf-8")       # a half-written last line
    lt = LiveTries.load(d, allow_synthetic=True)
    assert lt.status == "refused" and "couldn't be loaded" in lt.message
    log.write_text("\n".join(l for l in good.splitlines() if '"learn"' not in l) + "\n", encoding="utf-8")
    assert "isn't in lab_log" in LiveTries.load(d, allow_synthetic=True).message


def test_missing_columns_mean_missing_values():
    d, fid = small_freeze()
    passed(d, fid, ["H10a@T2", "H5@T10/1%"])
    choose(d, fid, allow_synthetic=True)
    lt = LiveTries.load(d, allow_synthetic=True)
    fired, scored = lt.evaluate([{"mint": "A", "moment": 2, "same_name_1h": 0},
                                 {"mint": "B", "moment": 10, "busy_by_t": 1}])
    assert [(f["mint"], f["try_id"]) for f in fired] == [("A", "H10a@T2")]
    assert scored == {"H10a@T2": 1, "H5@T10/1%": 1}


def test_every_frozen_try_matches_the_lab():
    """All tries of a freeze -- every group and kind, both models -- applied live to rows given as dicts (None for
    missing) fire exactly where the lab's own functions do on the same rows read from the dataset file."""
    d, fid = small_freeze()
    fr = json.loads((d / fid / "freeze.json").read_text(encoding="utf-8"))
    import joblib
    from tracker.live_tries import LiveTry
    tries = []
    for e in fr["tries"]:
        if e["threshold"] is None:
            continue
        t = LiveTry(e)
        if t.model_name:
            f = d / fid / f"model_T{t.moment}_{t.model_name}.joblib"
            if not f.exists():
                continue
            t.model = joblib.load(f)
        tries.append(t)
    kinds = {t.idea.kind for t in tries}
    assert {"low", "high", "eq0", "eq1", "ge1"} <= kinds and {"lr", "gb"} <= {t.model_name for t in tries}
    lt = LiveTries("live", "test", fid, tries)
    rows = lab.counted(lab.read_dataset(d / "ds.csv.gz"))
    recs = rows.astype(object).where(rows.notna(), None).to_dict("records")
    fired, _ = lt.evaluate(recs)
    live = {(f["try_id"], f["mint"]) for f in fired}
    want = set()
    for t in tries:
        g = lab.group(rows[rows["moment"] == t.moment], t.idea.group)
        if t.model_name:
            g = g.copy()
            g[t.idea.clue] = lab.model_scores(t.model, g)
        m = lab.alert_mask(g, t.idea, t.threshold)
        want |= {(t.try_id, mint) for mint in g.loc[m.astype(bool), "mint"]}
    assert live == want and len(want) > 100, (len(live), len(want))
    lr = [f for f in fired if f["try_id"].startswith("H13lr")]
    assert lr and all(len(f["reasons"]) >= 2 for f in lr)


def test_a_changed_model_file_is_refused():
    d, fid = small_freeze()
    models = sorted((d / fid).glob("model_T10_*.joblib"))
    assert models, "the small made-up freeze trains its models (fixed seed)"
    passed(d, fid, ["H10a@T2"])
    choose(d, fid, ["H10a@T2"], allow_synthetic=True)
    models[0].write_bytes(models[0].read_bytes() + b"x")
    lt = LiveTries.load(d, allow_synthetic=True)
    assert lt.status == "refused" and "model file" in lt.message


def test_rows_with_missing_values_and_reasons():
    d, fid = small_freeze()
    passed(d, fid, ["H10a@T2", "H11a@T2"])
    choose(d, fid, allow_synthetic=True)
    lt = LiveTries.load(d, allow_synthetic=True)
    base = {k: None for k in CLUE_COLUMNS}
    rows = [dict(base, mint="A", moment=2, same_name_1h=0, socials=2, meta_trades_ok=None),
            dict(base, mint="B", moment=2, same_name_1h=3, socials=None, meta_trades_ok=None),
            dict(base, mint="C", moment=5, same_name_1h=0, socials=4, meta_trades_ok=None)]
    fired, scored = lt.evaluate(rows)
    got = {(f["mint"], f["try_id"]): f["reasons"] for f in fired}
    assert got == {("A", "H10a@T2"): ["No other coin with this name in the last hour"],
                   ("A", "H11a@T2"): ["2 social links"]}
    assert scored == {"H10a@T2": 2, "H11a@T2": 2}


def test_every_idea_has_plain_words():
    for idea in lab.IDEAS:
        if idea.kind != "avoid":
            assert REASONS[idea.id](3.0)
    assert set(CLUE_COLUMNS) <= set(CLUE_WORDS)


def test_live_fires_exactly_where_the_lab_does():
    """The lab demo (made-up coins with a planted pattern): learn, freeze, check. Its passing tries, applied live to
    the same rows one dict at a time-style (None for missing), fire on exactly the rows past_alerts.csv marks."""
    d = pathlib.Path(tempfile.mkdtemp())
    ds = d / "dataset.csv.gz"
    write(make_rows(seed=3, days=12, per_day=6000), ds)
    res = lab.check(d, lab.learn(ds, d, synthetic=True))
    fid, ok = res["freeze"], res["passed"]
    assert ok, "the demo's planted pattern should pass"
    choose(d, fid, allow_synthetic=True)
    lt = LiveTries.load(d, trade_feed=True, allow_synthetic=True)
    assert {t.try_id for t in lt.tries} == set(ok)
    rows = lab.counted(pd.read_csv(ds, low_memory=False))
    recs = rows.astype(object).where(rows.notna(), None).to_dict("records")
    fired, _ = lt.evaluate(recs)
    live = {(f["try_id"], f["mint"], f["moment"]) for f in fired}
    pa = pd.read_csv(d / fid / "past_alerts.csv")
    pa = pa[pa["above_bar"] == 1]
    want = {(v.split(":", 1)[1], m, int(mo)) for v, m, mo in zip(pa["model_version"], pa["mint"], pa["moment_min"])}
    assert live == want, (len(live), len(want), sorted(live ^ want)[:5])
    h13 = [f for f in fired if f["try_id"].startswith("H13")]
    assert any(t.startswith("H13") for t in ok) == bool(h13)
    assert all(f["reasons"][0].startswith("Model score") for f in h13)


def test_logistic_reasons_name_the_right_clues():
    """Even when training dropped an all-missing clue (the imputer removes it and every later column shifts), the
    reasons name the inputs that really pushed the score, and a was-it-missing input is worded from the coin itself."""
    rows = lab.counted(make_rows(seed=2, days=8, per_day=1500))
    rows = rows[rows["moment"] == 10].copy()
    rows["n_sells"] = np.nan                                       # never seen in training: dropped by the imputer
    model = lab.fit_models(rows)["lr"]
    assert not isinstance(model, str), model
    names = list(model.named_steps["impute"].get_feature_names_out())
    assert "n_sells" not in names and any(n.startswith("missingindicator_") for n in names)
    ok = lab._model_rows(rows)
    X = ok[list(CLUE_COLUMNS)].astype(float)
    z = np.asarray(model[:-1].transform(X))
    contrib = z * model.named_steps["model"].coef_[0]
    for i in range(50):
        top = lr_top_clues(model, X.iloc[[i]])
        expect = [names[j] for j in np.argsort(-contrib[i]) if contrib[i][j] > 0][:3]
        assert [c if not isinstance(v, str) else f"missingindicator_{c}" for c, v in top] == expect
        for c, v in top:
            if isinstance(v, str):
                assert v == ("missing" if pd.isna(X.iloc[i][c]) else "known")
            else:
                assert v == X.iloc[i][c]


if __name__ == "__main__": run(globals())
