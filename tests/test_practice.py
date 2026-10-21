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
                         (lambda m: m["tries"][0]["idea"].update(id="H99"), "not one of the lab's ideas"),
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


def test_a_plain_idea_must_be_the_labs_own():
    d = tmp()
    vid = make_version(d, 1)
    lab_h6 = {"id": "H6", "clue": "creator_sold", "kind": "eq0", "group": "trade"}
    h6 = {"try": f"{vid}:H6@T10", "idea": lab_h6, "moment": 10, "cutoff": None, "threshold": 0.0,
          "learn": {"base": 0.02, "alerts": 5, "runners": 1}}
    edit_manifest(d, vid, lambda m: m["tries"].append(h6))
    lt = P.load(d)                                                     # the lab's own H6: runs
    assert lt.status == "live" and f"{vid}:H6@T10" in [t.try_id for t in lt.tries], lt.message
    fired, _ = lt.evaluate([dict(busy_row("A"), creator_sold=0)])
    assert [f["reasons"] for f in fired if f["try_id"] == f"{vid}:H6@T10"] == [["The creator hasn't sold"]]
    # a known id on another clue, kind or group would carry a false reason: refused
    for bad in ({"clue": "n_buyers", "kind": "high"}, {"kind": "eq1"}, {"group": "all"}):
        vid = make_version(d, 2)
        edit_manifest(d, vid, lambda m: m["tries"].append(dict(h6, **{"try": f"{vid}:H6@T10",
                                                                       "idea": dict(lab_h6, **bad)})))
        lt = _refused(d, "not one of the lab's ideas")
        assert "H6 on " in lt.message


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
    assert runner.status_text(T + 660).endswith(f"; practice {vid}: 2 picks today UTC")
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


def spy_loader(seen):
    """P.load, but every evaluate call notes the moments of the rows it was given."""
    def loader(*a, **k):
        lt = P.load(*a, **k)
        real = lt.evaluate
        lt.evaluate = lambda rows: seen.append(sorted(r["moment"] for r in rows)) or real(rows)
        return lt
    return loader


def quiet_coin(store, tag, created):
    """A coin with only its 1-minute snapshot: its 2-minute row is scored at created + 122, and no practice try
    (10-minute trade ideas) can pick it -- a tick that writes nothing to practice.db."""
    launch(store, tag, created)
    snapshot(store, tag, created)


def test_a_broken_practice_book_stays_failing_until_a_pick_is_written():
    lab_dir = tmp()
    vid = make_version(lab_dir, 1)
    seen = []
    d, store, runner, logs = psetup(SOLD_IDEA, lab_dir=lab_dir, loader=spy_loader(seen))
    real_add = runner.practice_book.add
    runner.practice_book.add = lambda a: 1 / 0                            # e.g. practice.db became read-only
    busy_coin(store, "A", T)
    runner.tick(T + 660)
    quiet_coin(store, "B", T + 700)
    runner.tick(T + 822)                                                  # practice scored B's row, wrote nothing
    assert 2 in seen[-1] and runner.practice_errors == 1
    busy_coin(store, "C", T + 1000)
    runner.tick(T + 1660)                                                 # another pick: fails again
    said = [m for m in logs if m.startswith("practice: error") or "working again" in m]
    assert len(said) == 1 and "ZeroDivisionError" in said[0] and runner.practice_errors == 2       # once per streak
    assert f"; practice {vid}: 0 picks today UTC (failing: ZeroDivisionError" in runner.status_text(T + 1660)
    runner.practice_book.add = real_add                                   # fixed: the next pick is written
    quiet_coin(store, "E", T + 2000)
    runner.tick(T + 2122)
    assert runner.practice_failing is not None                            # a quiet tick still proves nothing
    busy_coin(store, "D", T + 2200)
    runner.tick(T + 2860)
    assert [a["mint"] for a in runner.practice_book.recent()] == [mint("D")] * 2
    assert [m for m in logs if "working again" in m] == ["practice: working again (2 error(s) so far)"]
    assert runner.status_text(T + 2860).endswith(f"; practice {vid}: 2 picks today UTC")
    assert len(runner.book.recent()) == 3 and runner.state == "on"         # real alerts never noticed
    runner.stop()


def test_a_failing_counter_write_is_logged_once():
    lab_dir = tmp()
    vid = make_version(lab_dir, 1)
    seen = []
    d, store, runner, logs = psetup(SOLD_IDEA, lab_dir=lab_dir, loader=spy_loader(seen))
    real_count = runner.practice_book.count_many
    runner.practice_book.count_many = lambda counts, ts=None: 1 / 0
    busy_coin(store, "A", T)
    runner.tick(T + 660)                                                  # the pick is written, its counters not
    for i in range(10):                                                   # 10 minutes: a quiet row + a flush each
        quiet_coin(store, f"Q{i}", T + 700 + 60 * i)
        runner.practice_counts[(f"{vid}:H13gb@T10/1%", "scored")] += 1
        runner.tick(T + 822 + 60 * i)
        assert 2 in seen[-1]                                              # practice scored the quiet row
    assert runner.practice_errors == 11 and len(runner.practice_book.recent()) == 2
    said = [m for m in logs if m.startswith("practice: error") or "working again" in m]
    assert len(said) == 1 and "ZeroDivisionError" in said[0]                                 # one line, not 20
    assert "(failing: ZeroDivisionError" in runner.status_text(T + 1362)
    runner.practice_book.count_many = real_count
    runner.practice_counts[(f"{vid}:H13gb@T10/1%", "scored")] += 1
    runner.tick(T + 1422)
    assert [m for m in logs if "working again" in m] == ["practice: working again (11 error(s) so far)"]
    assert "failing" not in runner.status_text(T + 1422)
    runner.stop()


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


def test_working_again_once_the_version_can_be_read():
    lab_dir = tmp()
    vid = make_version(lab_dir, 1)
    broken = [True]

    def loader(*a, **k):
        if broken[0]:
            raise OSError("disk says no")
        return P.load(*a, **k)
    d, store, runner, logs = psetup(SOLD_IDEA, lab_dir=lab_dir, loader=loader)
    runner.tick(T)
    runner.tick(T + 1)
    assert runner.practice_errors == 3 and not any("working again" in m for m in logs)
    broken[0] = False
    runner.tick(T + 2)
    assert [m for m in logs if "working again" in m] == ["practice: working again (3 error(s) so far)"]
    assert runner.status_text(T + 2).endswith(f"; practice {vid}: 0 picks today UTC")
    runner.stop()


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
        assert [a["mint"] for a in runner.practice_book.recent()] == [mint("A")] * 2
        runner._flush_counts(T + 2000)
        got = {(k[1], k[2]): n for k, n in runner.practice_book.counts().items()}
        assert got[(f"{vid}:H13gb@T10/1%", "capped")] == 1
        assert sum("reached the daily safety cap (1 picks this UTC day)" in m for m in logs) == 2
        assert not any("no more for it today" in m for m in logs)
        runner.stop()
        store.close()
        # a restart the same UTC day: the cap is read back from practice.db, not started again from 0
        store = Store(d / "v1", clock=Clock(T + 2500))
        again = LiveRunner(store, d / "v1", lab_dir, log=logs.append, tries_loader=fixed_tries())
        again.start(background=False)
        again.tick(T + 2500)
        busy_coin(store, "C", T + 3000)
        again.tick(T + 3660)
        assert [a["mint"] for a in again.practice_book.recent()] == [mint("A")] * 2       # C: capped, not saved
        again._flush_counts(T + 3700)
        got = {(k[1], k[2]): n for k, n in again.practice_book.counts().items()}
        assert got[(f"{vid}:H13gb@T10/1%", "capped")] == 2 and got[(f"{vid}:H13lr@T10/1%", "capped")] == 2
        # the next UTC day starts again from 0
        nxt = (T // 86400 + 1) * 86400 + 60
        busy_coin(store, "D", nxt)
        again.tick(nxt + 660)
        assert sorted(a["mint"] for a in again.practice_book.recent()) == [mint("A")] * 2 + [mint("D")] * 2
        again.stop()
        store.close()
    finally:
        S.PRACTICE_MAX_PER_DAY = old
    out = P.card(d / "v1", lab_dir, now=nxt + 700)                  # /api/practice says the sample is cut short
    bv = out["by_version"][0]
    assert (bv["version"], bv["picks"], bv["capped"]) == (vid, 2, 4)
    gb = [c for c in out["scorecard"]["ideas"] if c["try"] == f"{vid}:H13gb@T10/1%"][0]
    assert gb["capped"] == 2 and "2 more picks were not saved: the daily safety cap" in gb["why"]
    assert "cut short" in gb["why"]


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
    assert code == 200 and set(body) == {"current", "running", "why_off", "versions", "alerts", "by_version",
                                         "scorecard"}
    assert body["running"] is None and body["why_off"] is None          # no live part given: unknown
    assert body["current"]["version"] == v2 and len(body["current"]["tries"]) == 2          # the whole manifest
    assert [v["version"] for v in body["versions"]] == [v2, v1]                            # newest first
    top = body["versions"][0]
    assert top["is_current"] is True and "tries" not in top and top["try_ids"] == [f"{v2}:H13gb@T10/1%",
                                                                                   f"{v2}:H13lr@T10/1%"]
    assert top["trained_through"] == T - 7200 + 2 and top["versions"] == lab.library_versions()
    bv = {b["version"]: b for b in body["by_version"]}
    assert [b["version"] for b in body["by_version"]] == [v2, v1]
    assert set(bv[v1]) == {"version", "trained_through", "picks", "graded", "runners", "hit", "base", "paper_usd",
                           "no_price_data", "capped"}
    assert bv[v1]["capped"] == bv[v2]["capped"] == 0
    # v1's two models both picked KNOWN: one coin, judged once (its earliest pick, the graded one)
    assert (bv[v1]["picks"], bv[v1]["graded"], bv[v1]["runners"], bv[v1]["hit"], bv[v1]["base"]) == (1, 1, 1, 1.0, 0.02)
    assert bv[v1]["paper_usd"] > 0 and bv[v1]["no_price_data"] == 0
    assert (bv[v2]["picks"], bv[v2]["graded"], bv[v2]["hit"], bv[v2]["base"]) == (1, 0, None, 0.025)
    alerts = body["alerts"]
    assert [a["mint"] for a in alerts] == [OTHER, KNOWN, KNOWN] and "row" not in alerts[0]       # newest first
    assert alerts[0]["name"] == "Duck" and alerts[0]["freeze_id"] == v2 and alerts[0]["reasons"][0].startswith("Model")
    assert alerts[0]["age_at_alert_s"] == 604.0 and alerts[2]["runner"] == 1
    card = body["scorecard"]
    assert card["freeze"] == v2 and card["alerts_total"] == 3 and card["status"] == "Unproven"
    assert card["why"] == "no practice try has 200 graded practice picks that pass the bar" and card["note"] == P.NOTE
    live = [c for c in card["ideas"] if c["live"]]
    assert sorted(c["try"] for c in live) == [f"{v2}:H13gb@T10/1%", f"{v2}:H13lr@T10/1%"]
    old = [c for c in card["ideas"] if c["freeze"] == v1 and c["try"] == f"{v1}:H13gb@T10/1%"][0]
    assert old["all"]["runners"] == 1 and old["all"]["base"] == 0.02 and not old["live"]
    assert all(c["base_from"] == "this practice version's training data" for c in card["ideas"])
    assert live[0]["why"] == "0/200 practice picks graded so far -- too early to judge"
    assert card["luck_limit"] == 0.05 / 4                         # v1's two tries made picks, plus v2's two


def test_api_practice_empty_and_cached():
    from tracker import api
    d, db = api_fixture(with_practice=False)
    srv, base = serve(db)
    try:
        code, body = get(f"{base}/api/practice")
    finally:
        srv.shutdown()
    assert code == 200 and body == {"current": None, "versions": [], "alerts": [], "by_version": [], "scorecard": None,
                                    "running": None, "why_off": None}
    d, db = api_fixture()
    first = api.practice_info(db, NOW)
    assert api.practice_info(db, NOW + api.CARD_TTL_S - 1) is first                       # kept a little while
    (pathlib.Path(db).parent.parent / "lab" / "practice" / P.CURRENT_FILE).unlink()
    later = api.practice_info(db, NOW + api.CARD_TTL_S + 1)
    assert later["current"] is None and later["scorecard"]["status"] == "No practice version running"
    assert later["scorecard"]["why"] == "no practice version is running, so there are no new practice picks"
    assert len(later["by_version"]) == 2                                                  # the history stays


def graded_pick(book, m, vid, name, i, runner, p24=1.0):
    """One practice pick, graded (made like tests/test_scorecard.py's alerts)."""
    from tests.test_scorecard import alert
    a = alert(i, runner, mint=m, try_id=f"{vid}:H13{name}@T10/1%", p24=p24)
    book.add({k: a[k] for k in ("mint", "try_id", "moment_min", "created", "alert_ts", "sol_usd")}
             | {"freeze_id": vid, "due_ts": a["created"] + 120, "score": 0.5, "threshold": 0.0, "reasons": ["x"]})
    got = [x for x in book.recent() if x["mint"] == m and x["try_id"] == a["try_id"]][0]
    book.set_grade(got["id"], {"graded_ts": a["graded_ts"], "runner": a["runner"], "entry_sol": a["entry_sol"],
                               "p24_x": a["p24_x"], "mins_to_10x": a["mins_to_10x"]})


def test_by_version_counts_each_coin_once():
    d = tmp()
    vid = make_version(d / "lab", 1, with_models=False)
    book = AlertBook(d / "v1" / P.BOOK_FILE)
    graded_pick(book, "COIN1", vid, "gb", 0, 1)                           # both models picked the same coin
    graded_pick(book, "COIN1", vid, "lr", 0, 1)
    book.close()
    out = P.card(d / "v1", d / "lab", now=NOW)
    bv = out["by_version"][0]
    one = [c for c in out["scorecard"]["ideas"] if c["try"] == f"{vid}:H13gb@T10/1%"][0]["all"]
    assert (bv["picks"], bv["graded"], bv["runners"]) == (1, 1, 1) and one["runners"] == 1
    assert bv["paper_usd"] == one["paper_usd"] > 0                          # one coin, one $50 paper test


def test_a_practice_try_is_never_called_proven():
    from tests.test_scorecard import BASE
    from tracker.scorecard import PROVEN_MIN
    d = tmp()
    old = make_version(d / "lab", 1, with_models=False, current=False, base=BASE)
    vid = make_version(d / "lab", 2, with_models=False, base=BASE)
    book = AlertBook(d / "v1" / P.BOOK_FILE)
    graded_pick(book, "OLD1", old, "gb", 0, 0)
    for i in range(PROVEN_MIN):                                            # 1 runner in 10: passes the real bar
        graded_pick(book, f"M{i}", vid, "gb", i, 1 if i % 10 == 0 else 0)
    book.close()
    sc = P.card(d / "v1", d / "lab", now=NOW)["scorecard"]
    gb = [c for c in sc["ideas"] if c["try"] == f"{vid}:H13gb@T10/1%"][0]
    assert sc["status"] == gb["status"] == P.PASSING == "Passing so far (practice)"
    assert gb["why"].startswith("passes the bar on all 200 graded practice picks") and "not a buy signal" in gb["why"]
    assert "not a buy signal" in sc["why"] and sc["note"] == P.NOTE and gb["base_from"] == P.BASE_FROM
    assert '"Proven"' not in json.dumps(sc)                                  # the extension's "passed the bar" words
    assert sc["luck_limit"] == 0.05 / 3                                     # P1's gb made a pick, plus P2's two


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
    assert t.live_status()["practice"] == {"version": "P3-20261021", "why_off": None}
    t.live.practice_version = lambda: None
    t.live.practice_why_off = lambda: "version P3-20261021 was trained with other Python/library versions"
    assert t.live_status()["practice"] == {"version": None, "why_off": t.live.practice_why_off()}
    t.live.practice_version = lambda: 1 / 0                                # broken: the status page still answers
    assert t.live_status()["practice"] == {"version": None, "why_off": "the tracker's practice state can't be read"}
    t.live.state = "off: x"
    assert t.live_status()["practice"] == {"version": None, "why_off": "the live part is off: x"}
    t.live = None
    assert t.live_status()["practice"] == {"version": None, "why_off": "the live part is off"}
    t.store.close()


def test_api_practice_says_when_the_tracker_refused_the_version():
    from tracker.main import Tracker
    d, db = api_fixture()
    lab_dir = pathlib.Path(db).parent.parent / "lab"
    v1, v2 = "P1-20261020", "P2-20261020"
    # the real thing: the tracker's live part refuses current.json's version (trained with other libraries)
    edit_manifest(lab_dir, v2, lambda m: m.update(versions={**lab.library_versions(), "scikit-learn": "0.0"}))
    store = Store(tmp())
    runner = LiveRunner(store, tmp(), lab_dir, log=lambda m: None)
    runner.state, runner.practice_book = "on", object()
    runner.practice_tries = P.load(lab_dir)
    assert runner.practice_tries.status == "refused" and runner.practice_version() is None
    state = Tracker._practice(runner)
    store.close()
    assert state["version"] is None and "other Python/library versions" in state["why_off"]
    status = {"on": True, "text": "on", "ideas": 0, "practice": state}
    srv, base = serve(db, live_status=lambda: status)
    try:
        body = get(f"{base}/api/practice")[1]
        assert body["current"]["version"] == v2                            # what current.json names...
        assert body["running"] is False and "other Python/library versions" in body["why_off"]   # ...isn't running
        card = body["scorecard"]
        assert card["status"] == P.NO_VERSION and not any(c["live"] for c in card["ideas"])
        assert card["why"].startswith("no practice version is running (version P2-20261020 was trained with other")
        assert len(body["by_version"]) == 2 and len(body["alerts"]) == 3                 # the history stays
        status["practice"] = {"version": v2, "why_off": None}               # now it runs: rebuilt at once, no wait
        body = get(f"{base}/api/practice")[1]
        assert body["running"] is True and body["why_off"] is None and body["scorecard"]["status"] == "Unproven"
        assert sorted(c["try"] for c in body["scorecard"]["ideas"] if c["live"]) == [f"{v2}:H13gb@T10/1%",
                                                                                   f"{v2}:H13lr@T10/1%"]
        status["practice"] = {"version": v1, "why_off": None}               # current.json moved on, not loaded yet
        body = get(f"{base}/api/practice")[1]
        assert body["running"] is False and "still running version P1-20261020" in body["why_off"]
        assert sorted(c["try"] for c in body["scorecard"]["ideas"] if c["live"]) == [f"{v1}:H13gb@T10/1%",
                                                                                   f"{v1}:H13lr@T10/1%"]
    finally:
        srv.shutdown()
    srv, base = serve(db, live_status=lambda: 1 / 0)                       # a broken live part: never "running"
    try:
        body = get(f"{base}/api/practice")[1]
        assert body["running"] is False and body["why_off"] == "the tracker's live part can't be read"
    finally:
        srv.shutdown()
    d2, db2 = api_fixture(with_practice=False)                             # no practice data: the tracker's words
    srv, base = serve(db2, live_status=lambda: {"on": True, "practice": {"version": None,
                                                                         "why_off": "no practice version yet"}})
    try:
        body = get(f"{base}/api/practice")[1]
        assert body == {"current": None, "versions": [], "alerts": [], "by_version": [], "scorecard": None,
                        "running": False, "why_off": "no practice version yet"}
    finally:
        srv.shutdown()


def test_the_runner_says_why_practice_is_off():
    lab_dir = tmp()
    make_version(lab_dir, 1, versions={**lab.library_versions(), "scikit-learn": "0.0"})
    d, store, runner, logs = psetup(SOLD_IDEA, lab_dir=lab_dir)
    assert runner.practice_version() is None and "other Python/library versions" in runner.practice_why_off()
    assert runner.status_text(T).endswith(f"; practice off: {runner.practice_why_off()}")
    vid = make_version(lab_dir, 2)
    runner.tick(T)
    assert runner.practice_version() == vid and runner.practice_why_off() is None
    runner.state = "starting"
    assert runner.practice_why_off() == "the live part is starting"
    runner.state = "on"
    runner.stop()


if __name__ == "__main__": run(globals())
