import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import json
import os
import subprocess
import tempfile
import threading
import time
from tests._t import run
from tests.test_dataset import mint, tr
from tests.test_scanner import SOLD_IDEA, T, Clock, fixed_tries, launch, snapshot, snapshots_done
from tracker import lab
from tracker import practice as P
from tracker.alerts import AlertBook
from tracker.dataset import CLUE_COLUMNS
from tracker.live_tries import LiveTries
from tracker.scanner import LIVE_MAX_LATE_S, LiveRunner
from tracker.store import Store

_MODELS = {}


def models():
    """The lab's own two models (fit_models), trained once on made-up 10-minute rows."""
    if not _MODELS:
        from tracker.synth import make_rows
        rows = lab.counted(make_rows(seed=2, days=4, per_day=500))      # the rows the lab learns from
        got = lab.fit_models(rows[rows["moment"] == 10])
        assert not any(isinstance(m, str) for m in got.values()), got
        _MODELS.update(got)
    return _MODELS


def tentry(vid, name, thr, moment=10, base=0.02):
    """One manifest try, in the lab freeze entry format (like lab._h13_tries)."""
    return {"try": f"{vid}:H13{name}@T{moment}/1%", "idea": {"id": f"H13{name}", "clue": f"score_{name}",
                                                            "kind": "high", "group": "trade"},
            "moment": moment, "cutoff": 1, "threshold": thr, "learn": {"base": base, "alerts": 5, "runners": 1}}


def set_current(lab_dir, vid, stamp=None):
    p = P.practice_dir(lab_dir) / P.CURRENT_FILE
    tmp = p.parent / "current.tmp"
    tmp.write_text(json.dumps({"version": vid, "set_at": time.time()}), encoding="utf-8")
    os.replace(tmp, p)                                              # atomic, as the trainer writes it
    if stamp is not None:
        os.utime(p, ns=(stamp, stamp))


def make_version(lab_dir, n, thr=0.0, moment=10, versions=None, current=True, with_models=True, base=0.02):
    import joblib
    vid = f"P{n}-20261020"
    vdir = P.practice_dir(lab_dir) / vid
    vdir.mkdir(parents=True, exist_ok=True)
    if with_models:
        for name, m in models().items():
            joblib.dump(m, vdir / f"model_T{moment}_{name}.joblib")
    man = {"version": vid, "n": n, "trained_at": T - 3600 + n, "trained_through": T - 7200 + n, "rows": 1000,
           "coins": 400, "runners": 7, "versions": versions or lab.library_versions(), "note": "made-up test rows",
           "tries": [tentry(vid, "gb", thr, moment, base), tentry(vid, "lr", thr, moment, base)]}
    (vdir / P.MANIFEST_FILE).write_text(json.dumps(man), encoding="utf-8")
    if current:
        set_current(lab_dir, vid)
    return vid


def edit_manifest(lab_dir, vid, fn):
    p = P.practice_dir(lab_dir) / vid / P.MANIFEST_FILE
    man = json.loads(p.read_text(encoding="utf-8"))
    fn(man)
    p.write_text(json.dumps(man), encoding="utf-8")


def busy_row(m="A"):
    return dict({c: None for c in CLUE_COLUMNS}, mint=m, moment=10, busy_by_t=1, meta_trades_ok=1, n_trades=50)


def tmp():
    return pathlib.Path(tempfile.mkdtemp())


# ---------------------------------------------------------------- loading a version
def test_no_version_means_no_practice_picks():
    lt = P.load(tmp())
    assert lt.status == "none" and lt.message == "no practice version yet" and lt.tries == []
    assert lt.evaluate([busy_row()]) == ([], {})


def test_the_current_version_runs_the_lab_models():
    d = tmp()
    make_version(d, 1, current=False)
    vid = make_version(d, 2)
    lt = P.load(d)
    assert lt.status == "live" and lt.freeze_id == vid and "2 practice tries" in lt.message, lt.message
    assert [t.try_id for t in lt.tries] == [f"{vid}:H13gb@T10/1%", f"{vid}:H13lr@T10/1%"]
    assert {t.model_name for t in lt.tries} == {"gb", "lr"} and all(t.model is not None for t in lt.tries)
    fired, scored = lt.evaluate([busy_row("A"), dict(busy_row("Q"), busy_by_t=0)])   # Q: not busy, never scored
    assert scored == {f"{vid}:H13gb@T10/1%": 1, f"{vid}:H13lr@T10/1%": 1}
    assert sorted((f["mint"], f["freeze_id"]) for f in fired) == [("A", vid), ("A", vid)]
    assert all(f["reasons"][0].startswith("Model score") for f in fired)


def _refused(d, text):
    lt = P.load(d)
    assert lt.status == "refused" and text in lt.message and lt.tries == [], (lt.status, lt.message)
    return lt


def test_refusals_have_plain_reasons():
    d = tmp()
    vid = make_version(d, 1, versions={**lab.library_versions(), "scikit-learn": "0.0"})
    lt = _refused(d, "other Python/library versions")
    assert lt.freeze_id == vid and "train a new version" in lt.message
    vid = make_version(d, 2)
    assert P.load(d).status == "live"
    (P.practice_dir(d) / P.CURRENT_FILE).write_text("{broken", encoding="utf-8")
    _refused(d, "can't be read")
    set_current(d, "../../secrets")                                  # never a path outside the practice folder
    _refused(d, "names no proper version")
    set_current(d, "P9-20261020")
    _refused(d, "has no manifest.json")
    set_current(d, vid)
    for change, text in ((lambda m: m["tries"][0].update(threshold=None), "no usable cut-off"),
                         (lambda m: m["tries"].append(m["tries"][0]), "listed twice"),
                         (lambda m: m["tries"][0]["idea"].update(id="H99"), "unknown idea"),
                         (lambda m: m["tries"][0]["idea"].update(clue="n_buyers"), "not one of the lab's models"),
                         (lambda m: m["tries"][0].pop("idea"), "damaged try")):
        vid = make_version(d, 3)
        edit_manifest(d, vid, change)
        _refused(d, text)
    vid = make_version(d, 4)
    (P.practice_dir(d) / vid / P.MANIFEST_FILE).write_text("{not json", encoding="utf-8")
    _refused(d, "manifest.json can't be read")
    vid = make_version(d, 5)
    (P.practice_dir(d) / vid / "model_T10_lr.joblib").unlink()
    _refused(d, "model_T10_lr.joblib is missing")
    vid = make_version(d, 6)
    (P.practice_dir(d) / vid / "model_T10_gb.joblib").write_bytes(b"not a model at all")
    _refused(d, "couldn't be loaded")


def test_a_model_trained_on_other_columns_is_refused():
    import joblib
    import pandas as pd
    from sklearn.linear_model import LogisticRegression
    d = tmp()
    vid = make_version(d, 1)
    other = LogisticRegression().fit(pd.DataFrame({"a": [0.0, 1.0, 2.0, 3.0], "b": [1.0, 0.0, 1.0, 0.0]}), [0, 0, 1, 1])
    joblib.dump(other, P.practice_dir(d) / vid / "model_T10_lr.joblib")
    _refused(d, "doesn't run on the clue columns")


def test_trade_tries_before_ten_minutes_wait_for_a_trade_feed():
    d = tmp()
    vid = make_version(d, 1, moment=5)
    lt = P.load(d)
    assert lt.status == "not_live" and lt.tries == [] and len(lt.not_live) == 2
    assert all("trade feed" in why for _, why in lt.not_live)
    assert P.load(d, trade_feed=True).status == "live"
    edit_manifest(d, vid, lambda m: [e.update(moment=7) for e in m["tries"]])
    lt = P.load(d, trade_feed=True)
    assert lt.status == "not_live" and "scored live only" in lt.not_live[0][1]


def test_reloads_when_current_changes_and_every_five_minutes():
    import joblib
    d = tmp()
    calls, loads, logs = [], [], []

    def loader(*a, **k):
        calls.append(1)
        return P.load(*a, **k)
    real_load = joblib.load

    def counting(*a, **k):
        loads.append(1)
        return real_load(*a, **k)
    w = P.PracticeWatch(d, log=logs.append, loader=loader)
    now = 1792040000.0
    assert w.check(now).status == "none" and len(calls) == 1
    joblib.load = counting
    try:
        v1 = make_version(d, 1)
        set_current(d, v1, stamp=1_000_000_000_000_000_000)
        first = w.check(now + 1)
        assert first.status == "live" and first.freeze_id == v1 and len(calls) == 2 and len(loads) == 2
        assert w.check(now + 10) is first and len(calls) == 2                 # unchanged: not re-read
        v2 = make_version(d, 2)
        set_current(d, v2, stamp=1_000_000_001_000_000_000)                  # a new version: read at once
        second = w.check(now + 20)
        assert second.freeze_id == v2 and len(calls) == 3 and len(loads) == 4
        again = w.check(now + 20 + P.RECHECK_S)                                 # and every five minutes
        assert len(calls) == 4 and len(loads) == 4                            # same model files: not unpickled again
        assert [t.model for t in again.tries] == [t.model for t in second.tries] and len(w._models) == 2
    finally:
        joblib.load = real_load
    (P.practice_dir(d) / P.CURRENT_FILE).unlink()
    assert w.check(now + 30 + P.RECHECK_S).status == "none" and w._models == {}
    said = [m for m in logs if m.startswith("practice:")]
    assert len(said) == 4 and all("learning only, not a buy signal" in m for m in said)
    assert f"practice: live -- version {v1}: 2 practice tries running" in said[1]


# ---------------------------------------------------------------- in the live part
def psetup(*entries, lab_dir=None, loader=None, before=None):
    d = tmp()
    lab_dir = lab_dir or d / "lab"
    if before:
        before(d)
    store = Store(d / "v1", clock=Clock(T - 60))
    logs = []
    runner = LiveRunner(store, d / "v1", lab_dir, log=logs.append, tries_loader=fixed_tries(*entries),
                        practice_loader=loader)
    runner.start(background=False)
    runner.tick(T - 60)
    assert runner.state == "on", runner.state
    return d, store, runner, logs


def busy_coin(store, tag, created):
    """A busy coin whose creator never sold, with its 10-minute trade download: ready to score at created + 10 min."""
    launch(store, tag, created)
    snapshot(store, tag, created)
    snapshots_done(store, tag)
    ids = store.wallet_ids([f"C{tag}", "w1"])
    store.clock.t = created + 650
    store.append("trades", {"mint": mint(tag), "age": 10, "fetched": created + 650, "pages": 1, "complete": True,
                            "why": "busy", "new": [tr(created, 0, ids[0]), tr(created, 30, ids[1]),
                                                   tr(created, 200, ids[1], "s")]}, created + 650)
    store.finish(mint(tag), "trades", 10, 2)


def test_practice_picks_go_to_their_own_book():
    lab_dir = tmp()
    vid = make_version(lab_dir, 1)
    d, store, runner, logs = psetup(SOLD_IDEA, lab_dir=lab_dir)
    busy_coin(store, "A", T)
    runner.tick(T + 660)
    real = runner.book.recent()
    assert [(a["try_id"], a["freeze_id"]) for a in real] == [("H6@T10", "F1")]
    picks = runner.practice_book.recent()
    assert sorted(a["try_id"] for a in picks) == [f"{vid}:H13gb@T10/1%", f"{vid}:H13lr@T10/1%"]
    for a in picks:                                                      # the same fields as a real alert
        assert a["freeze_id"] == vid and a["mint"] == mint("A") and a["moment_min"] == 10 and a["threshold"] == 0.0
        assert a["reasons"][0].startswith("Model score") and a["row"] == real[0]["row"]
        assert (a["created"], a["due_ts"], a["alert_ts"]) == (real[0]["created"], real[0]["due_ts"], T + 660)
        assert (a["ref_price_sol"], a["ref_mc_usd"], a["sol_usd"]) == (real[0]["ref_price_sol"],
                                                                       real[0]["ref_mc_usd"], real[0]["sol_usd"])
    assert (d / "v1" / "practice.db").exists() and {a["freeze_id"] for a in real} == {"F1"}
    assert runner.status_text(T + 660).endswith(f"; practice {vid}: 2 picks today")
    assert runner.practice_version() == vid
    assert sum("practice pick (learning only, not a buy signal)" in m for m in logs) == 2
    runner.tick(T + 670)
    assert len(runner.practice_book.recent()) == 2                       # one pick per coin per try
    runner._flush_counts(T + 700)
    day = AlertBook.day(T + 700)
    got = {(k[1], k[2]): n for k, n in runner.practice_book.counts().items()}
    assert got == {(f"{vid}:H13{m}@T10/1%", kind): 1 for m in ("gb", "lr") for kind in ("scored", "fired")}, got
    real_counts = runner.book.counts()
    assert real_counts[(day, "H6@T10", "fired")] == 1 and not any(k[1].startswith("P1") for k in real_counts)
    runner.stop()


def test_practice_runs_while_no_real_idea_is_live():
    lab_dir = tmp()
    vid = make_version(lab_dir, 1)
    d, store, runner, logs = psetup(lab_dir=lab_dir)                      # nothing has passed the bar
    busy_coin(store, "A", T)
    runner.tick(T + 660)
    assert runner.book.recent() == [] and len(runner.practice_book.recent()) == 2
    assert runner.status_text(T + 660).startswith("on (live: 0 live")


def test_late_rows_are_skipped_for_practice_too():
    lab_dir = tmp()
    vid = make_version(lab_dir, 1)
    d, store, runner, logs = psetup(SOLD_IDEA, lab_dir=lab_dir)
    busy_coin(store, "A", T)
    runner.tick(T + 600 + LIVE_MAX_LATE_S[10] + 60)                       # e.g. a backlog: too late for the lab's rule
    assert runner.book.recent() == [] and runner.practice_book.recent() == []
    runner._flush_counts(T + 1000)
    got = {(k[1], k[2]): n for k, n in runner.practice_book.counts().items()}
    assert got == {(f"{vid}:H13gb@T10/1%", "late"): 1, (f"{vid}:H13lr@T10/1%", "late"): 1}, got


def test_a_practice_crash_never_touches_real_alerts():
    lab_dir = tmp()
    vid = make_version(lab_dir, 1)
    broken = [True]

    def boom(rows):
        raise RuntimeError("practice model broke")

    def loader(*a, **k):
        lt = P.load(*a, **k)
        if broken[0]:
            lt.evaluate = boom
        return lt
    d, store, runner, logs = psetup(SOLD_IDEA, lab_dir=lab_dir, loader=loader)
    for i, tag in enumerate(("A", "B")):
        busy_coin(store, tag, T + 1000 * i)
        runner.tick(T + 1000 * i + 660)
    assert runner.state == "on" and [a["mint"] for a in runner.book.recent()] == [mint("B"), mint("A")]
    assert runner.practice_book.recent() == [] and runner.practice_errors == 2
    errors = [m for m in logs if m.startswith("practice: error")]
    assert len(errors) == 1 and "RuntimeError: practice model broke" in errors[0]          # once per streak
    assert "failing: RuntimeError" in runner.status_text(T + 1660)
    broken[0] = False                                                     # fixed (read again): picks come back
    busy_coin(store, "C", T + 2000)
    runner.tick(T + 2660)
    assert [a["mint"] for a in runner.practice_book.recent()] == [mint("C")] * 2
    assert any(m == "practice: working again (2 error(s) so far)" for m in logs)
    assert len(runner.book.recent()) == 3 and runner.state == "on"
    runner.practice_book.add = lambda a: 1 / 0                            # the practice book itself fails
    busy_coin(store, "D", T + 3000)
    runner.tick(T + 3660)
    assert len(runner.book.recent()) == 4 and runner.state == "on" and runner.practice_errors == 3


def test_a_loader_that_raises_never_touches_real_alerts():
    def loader(*a, **k):
        raise OSError("disk says no")
    d, store, runner, logs = psetup(SOLD_IDEA, loader=loader)
    busy_coin(store, "A", T)
    runner.tick(T + 660)
    runner.tick(T + 661)
    assert runner.state == "on" and len(runner.book.recent()) == 1 and runner.practice_errors >= 2
    assert sum(m.startswith("practice: error OSError") for m in logs) == 1
    assert runner.status_text(T + 661).endswith("; practice off: not read yet") and runner.practice_version() is None


def test_a_damaged_practice_book_leaves_real_alerts_alone():
    def before(d):
        (d / "v1").mkdir()
        (d / "v1" / "practice.db").write_bytes(b"this is not a database " * 200)
    lab_dir = tmp()
    make_version(lab_dir, 1)
    d, store, runner, logs = psetup(SOLD_IDEA, lab_dir=lab_dir, before=before)
    busy_coin(store, "A", T)
    runner.tick(T + 660)
    assert runner.state == "on" and len(runner.book.recent()) == 1 and runner.practice_book is None
    assert "; practice off: practice.db can't be opened (DatabaseError" in runner.status_text(T + 660)
    assert runner.practice_version() is None and any(m.startswith("practice: off -- practice.db") for m in logs)
    runner.stop()


def test_status_text_says_why_practice_is_off():
    d, store, runner, logs = psetup(SOLD_IDEA)
    assert runner.status_text(T).endswith("; practice off: no practice version yet")
    runner.stop()


def test_daily_safety_valve():
    import tracker.scanner as S
    lab_dir = tmp()
    vid = make_version(lab_dir, 1)
    d, store, runner, logs = psetup(lab_dir=lab_dir)
    old, S.PRACTICE_MAX_PER_DAY = S.PRACTICE_MAX_PER_DAY, 1
    try:
        for i, tag in enumerate(("A", "B")):
            busy_coin(store, tag, T + 1000 * i)
            runner.tick(T + 1000 * i + 660)
    finally:
        S.PRACTICE_MAX_PER_DAY = old
    assert [a["mint"] for a in runner.practice_book.recent()] == [mint("A")] * 2
    runner._flush_counts(T + 2000)
    got = {(k[1], k[2]): n for k, n in runner.practice_book.counts().items()}
    assert got[(f"{vid}:H13gb@T10/1%", "capped")] == 1 and sum("no more for it today" in m for m in logs) == 2


# ---------------------------------------------------------------- grading
G = 1792200000.0                                         # launch of the graded coin (as in test_alert_grader)


def pick(book, m, freeze, try_id, alert_age=600):
    book.add({"mint": m, "try_id": try_id, "freeze_id": freeze, "moment_min": 10, "created": G, "due_ts": G + 600,
              "alert_ts": G + alert_age, "score": 0.5, "threshold": 0.1, "reasons": ["Model score 50.0%"],
              "sol_usd": 150.0})


def test_practice_picks_are_graded_like_alerts():
    from tests.test_alert_grader import five_min
    from tracker.alert_grader import GRADE_AFTER_S
    from tracker.config import GRADE5M_AGE_H
    d = tmp()
    store = Store(d, clock=lambda: G)
    for m in ("COIN1", "COIN2"):
        store.add_coin({"mint": m, "created": G, "creator": "C", "name": "n", "symbol": "S", "trades_saved": 5})
        store.schedule(m, "grade5m", GRADE5M_AGE_H * 60, G + GRADE5M_AGE_H * 3600)
        c5 = five_min(G, [1.0] * 3 + [12.0] * 2 + [2.0] * 300)
        store.append("candles", {"mint": m, "interval": "5m", "fetched": G + 25.5 * 3600, "candles": c5},
                     G + 25.5 * 3600)
    store.flush()
    now = [G + GRADE_AFTER_S + 1]
    logs = []
    runner = LiveRunner(store, d, d / "lab", log=logs.append, clock=lambda: now[0])
    runner.book, runner.practice_book = AlertBook(d / "alerts.db"), AlertBook(d / "practice.db")
    pick(runner.book, "COIN1", "F1", "H6@T10")
    pick(runner.practice_book, "COIN1", "P1-20261020", "P1-20261020:H13gb@T10/1%")
    real, practice = runner._graders()
    runner._grade_pass(real, practice)
    a, p = runner.book.recent()[0], runner.practice_book.recent()[0]
    assert p["graded_ts"] == now[0] and p["runner"] == 1 and p["coarse"] == 1
    assert (p["runner"], p["entry_sol"], p["peak_x"]) == (a["runner"], a["entry_sol"], a["peak_x"])   # same rule
    assert "practice: graded 1 practice pick(s)" in logs and "live: graded 1 alert(s)" in logs
    pick(runner.book, "COIN2", "F1", "H6@T10")
    pick(runner.practice_book, "COIN2", "P1-20261020", "P1-20261020:H13gb@T10/1%")

    def boom(now):
        raise RuntimeError("practice grading broke")
    practice.grade_due = boom
    runner._grade_pass(real, practice)                                     # a practice failure: real grading goes on
    assert all(x["graded_ts"] is not None for x in runner.book.recent()) and real.passes == 2
    assert any(m.startswith("practice: grading error RuntimeError") for m in logs)
    runner.stop()


# ---------------------------------------------------------------- the API
NOW = 1792040000.0
KNOWN = "KnownCoin" + "1" * 35
OTHER = "OtherCoin" + "2" * 35


def api_fixture(with_practice=True):
    """tracker.db + practice.db in <tmp>/v1, the practice versions in <tmp>/lab/practice (manifests only)."""
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    root = pathlib.Path(d.name)
    s = Store(root / "v1")
    s.add_coin({"mint": KNOWN, "created": NOW - 900, "name": "Goose", "symbol": "GOOSE"})
    s.add_coin({"mint": OTHER, "created": NOW - 300, "name": "Duck", "symbol": "DUCK"})
    s.close()
    (root / "lab").mkdir()
    if not with_practice:
        return d, root / "v1" / "tracker.db"
    v1 = make_version(root / "lab", 1, thr=0.03, with_models=False, base=0.02)
    v2 = make_version(root / "lab", 2, thr=0.04, with_models=False, base=0.025)
    book = AlertBook(root / "v1" / "practice.db")
    for i, (m, vid, name) in enumerate(((KNOWN, v1, "gb"), (KNOWN, v1, "lr"), (OTHER, v2, "gb"))):
        created = NOW - 900 if m == KNOWN else NOW - 300
        book.add({"mint": m, "try_id": f"{vid}:H13{name}@T10/1%", "freeze_id": vid, "moment_min": 10,
                  "created": created, "due_ts": created + 600, "alert_ts": created + 602 + i, "score": 0.05,
                  "threshold": 0.03, "reasons": ["Model score 5.0% (boosting model; cut-off 3.0%; no simple reasons)"],
                  "row": {"n_trades": 50}, "ref_price_sol": 3e-8, "ref_mc_usd": 9000, "sol_usd": 150.0})
    first = book.recent()[-1]
    book.set_grade(first["id"], {"graded_ts": NOW, "entry_sol": 3e-8, "peak_x": 12.0, "runner": 1, "mins_to_10x": 30.0,
                                 "p24_x": 2.0, "dip": 0.9, "coarse": 0, "grade_note": None})
    book.close()
    return d, root / "v1" / "tracker.db"


def serve(db, **kw):
    from tracker.api import make_server
    srv = make_server(db, 0, clock=lambda: NOW, **kw)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def get(url):
    import urllib.request
    with urllib.request.urlopen(url, timeout=5) as r:
        return r.status, json.loads(r.read())


def test_api_practice_shape():
    d, db = api_fixture()
    srv, base = serve(db)
    try:
        code, body = get(f"{base}/api/practice")
    finally:
        srv.shutdown()
    v1, v2 = "P1-20261020", "P2-20261020"
    assert code == 200 and set(body) == {"current", "versions", "alerts", "by_version", "scorecard"}
    assert body["current"]["version"] == v2 and len(body["current"]["tries"]) == 2          # the whole manifest
    assert [v["version"] for v in body["versions"]] == [v2, v1]                            # newest first
    top = body["versions"][0]
    assert top["is_current"] is True and "tries" not in top and top["try_ids"] == [f"{v2}:H13gb@T10/1%",
                                                                                   f"{v2}:H13lr@T10/1%"]
    assert top["trained_through"] == T - 7200 + 2 and top["versions"] == lab.library_versions()
    bv = {b["version"]: b for b in body["by_version"]}
    assert [b["version"] for b in body["by_version"]] == [v2, v1]
    assert set(bv[v1]) == {"version", "trained_through", "picks", "graded", "runners", "hit", "base", "paper_usd",
                           "no_price_data"}
    assert (bv[v1]["picks"], bv[v1]["graded"], bv[v1]["runners"], bv[v1]["hit"], bv[v1]["base"]) == (2, 1, 1, 1.0, 0.02)
    assert bv[v1]["paper_usd"] > 0 and bv[v1]["no_price_data"] == 0
    assert (bv[v2]["picks"], bv[v2]["graded"], bv[v2]["hit"], bv[v2]["base"]) == (1, 0, None, 0.025)
    alerts = body["alerts"]
    assert [a["mint"] for a in alerts] == [OTHER, KNOWN, KNOWN] and "row" not in alerts[0]       # newest first
    assert alerts[0]["name"] == "Duck" and alerts[0]["freeze_id"] == v2 and alerts[0]["reasons"][0].startswith("Model")
    assert alerts[0]["age_at_alert_s"] == 604.0 and alerts[2]["runner"] == 1
    card = body["scorecard"]
    assert card["freeze"] == v2 and card["alerts_total"] == 3 and card["status"] == "Unproven"
    live = [c for c in card["ideas"] if c["live"]]
    assert sorted(c["try"] for c in live) == [f"{v2}:H13gb@T10/1%", f"{v2}:H13lr@T10/1%"]
    old = [c for c in card["ideas"] if c["freeze"] == v1 and c["try"] == f"{v1}:H13gb@T10/1%"][0]
    assert old["all"]["runners"] == 1 and old["all"]["base"] == 0.02 and not old["live"]


def test_api_practice_empty_and_cached():
    from tracker import api
    d, db = api_fixture(with_practice=False)
    srv, base = serve(db)
    try:
        code, body = get(f"{base}/api/practice")
    finally:
        srv.shutdown()
    assert code == 200 and body == {"current": None, "versions": [], "alerts": [], "by_version": [], "scorecard": None}
    d, db = api_fixture()
    first = api.practice_info(db, NOW)
    assert api.practice_info(db, NOW + api.CARD_TTL_S - 1) is first                       # kept a little while
    (pathlib.Path(db).parent.parent / "lab" / "practice" / P.CURRENT_FILE).unlink()
    later = api.practice_info(db, NOW + api.CARD_TTL_S + 1)
    assert later["current"] is None and later["scorecard"]["status"] == "Nothing has passed the bar yet"
    assert len(later["by_version"]) == 2                                                  # the history stays


def test_api_practice_loads_no_heavy_libraries():
    d, db = api_fixture()
    repo = pathlib.Path(__file__).resolve().parents[1]
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from tracker import api; "
            "out = api.practice_info(sys.argv[2], 1792040000.0); "
            "print(len(out['by_version']), int('pandas' in sys.modules), int('sklearn' in sys.modules))")
    out = subprocess.run([sys.executable, "-c", code, str(repo), str(db)], capture_output=True, text=True, timeout=120)
    assert out.stdout.split() == ["2", "0", "0"], (out.stdout, out.stderr[-500:])


def test_status_names_the_practice_version():
    from tests.test_main import mk
    d, db = api_fixture(with_practice=False)
    srv, base = serve(db, live_status=lambda: {"on": True, "text": "on", "ideas": 0,
                                               "practice": {"version": "P3-20261021"}})
    try:
        assert get(f"{base}/api/status")[1]["live"]["practice"] == {"version": "P3-20261021"}
    finally:
        srv.shutdown()
    d2, t = mk(NOW, live=True)
    t.live.state = "on"
    t.live.practice_version = lambda: "P3-20261021"
    assert t.live_status()["practice"] == {"version": "P3-20261021"}
    t.live.practice_version = lambda: 1 / 0                                # broken: the status page still answers
    assert t.live_status()["practice"] == {"version": None}
    t.live.state = "off: x"
    assert t.live_status()["practice"] == {"version": None}
    t.store.close()


if __name__ == "__main__": run(globals())
