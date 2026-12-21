import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import sqlite3
import tempfile
from tests._t import run
from tools.regrade import TrackerRunning, apply, plan
from tracker.grader import grade
from tracker.store import Store

DAY = 1792195200.0                                       # 2026-10-17 00:00 UTC


def flat(ts_list, price=1.0):
    return [[t, price, price, price, price] for t in ts_list]


def old_grade(store, mint, c1m, c5m, runner, peak):
    """A grade row as the old rule wrote it (here: a one-candle spike counted as a runner)."""
    for m in (2, 5):
        g = grade(m, DAY, c1m, c5m)
        store.put_grade(mint, m, {**g, "runner": runner, "peak": peak, "graduated": 0, "instant": 0, "audit": 0})
    store.update_coin(mint, graded=1)


def setup():
    d = pathlib.Path(tempfile.mkdtemp())
    s = Store(d, clock=lambda: DAY + 30 * 3600)
    one = flat(range(int(DAY), int(DAY) + 3601, 60))
    spike = [list(c) for c in one]
    spike[30] = [DAY + 1800, 1.0, 40.0, 1.0, 1.0]         # one dust candle at 40x: the old rule's "runner"
    five = flat(range(int(DAY), int(DAY) + 86401, 300))
    spike5 = [list(c) for c in five]
    spike5[6] = [DAY + 1800, 1.0, 40.0, 1.0, 1.0]         # the same trades in the 5-minute list
    s.add_coin({"mint": "SPIKE", "created": DAY, "trades_saved": 1})
    s.add_coin({"mint": "AWAY", "created": DAY, "trades_saved": 1})       # 5-minute list at another price level
    s.add_coin({"mint": "NOCANDLES", "created": DAY, "trades_saved": 1})  # grades whose candles weren't saved
    s.add_coin({"mint": "MOVED", "created": DAY, "trades_saved": 1})      # saved candles don't give its entry back
    away = [[c[0], 86.0, 86.0, 86.0, 86.0] for c in five]
    for mint, c1m, c5m in (("SPIKE", spike, spike5), ("AWAY", one, away), ("MOVED", one, five)):
        s.append("candles", {"mint": mint, "interval": "1m", "fetched": DAY + 15 * 3600, "candles": c1m}, DAY)
        s.append("candles", {"mint": mint, "interval": "5m", "fetched": DAY + 25.5 * 3600, "candles": c5m}, DAY)
    s.flush()
    old_grade(s, "SPIKE", spike, spike5, runner=1, peak=40.0)
    old_grade(s, "AWAY", one, away, runner=1, peak=86.0)
    old_grade(s, "NOCANDLES", one, five, runner=1, peak=40.0)
    old_grade(s, "MOVED", one, five, runner=1, peak=40.0)
    s.db.execute("UPDATE grades SET entry=2.0 WHERE mint='MOVED'")
    s.meta_set("heartbeat", DAY)                             # the tracker last beat long ago: it's stopped
    s.close()
    return d


def test_plan_regrades_and_marks_disagreeing_lists():
    d = setup()
    p = plan(d)
    assert p["changed"] == {("SPIKE", 2), ("SPIKE", 5)}      # the spike is no longer a runner
    assert all(u["runner"] == 0 for u in p["updates"] if u["mint"] == "SPIKE")
    assert p["incomplete"] == ["AWAY"]
    assert set(p["skipped"]) == {"NOCANDLES", "MOVED"}       # left exactly as they are
    db = sqlite3.connect(d / "tracker.db")                   # the plan writes nothing
    assert db.execute("SELECT SUM(runner) FROM grades").fetchone()[0] == 8
    db.close()


def test_apply_writes_one_transaction_after_a_backup():
    d = setup()
    p = plan(d)
    out = apply(d, p, now=DAY + 40 * 3600)
    assert pathlib.Path(out["backup"]).exists()
    db = sqlite3.connect(d / "tracker.db")
    runners = dict(db.execute("SELECT mint, SUM(runner) FROM grades GROUP BY mint").fetchall())
    assert runners == {"SPIKE": 0, "NOCANDLES": 2, "MOVED": 2}                 # AWAY's grades are gone
    graded = dict(db.execute("SELECT mint, graded FROM coins").fetchall())
    assert graded["AWAY"] == 2 and graded["SPIKE"] == 1
    db.close()
    assert (d / "regrade_log.jsonl").exists()


def test_apply_refuses_while_the_tracker_runs():
    d = setup()
    p = plan(d)
    s = Store(d, clock=lambda: DAY + 40 * 3600)
    s.meta_set("heartbeat", DAY + 40 * 3600 - 30)           # beat 30 s ago
    s.close()
    try:
        apply(d, p, now=DAY + 40 * 3600)
        assert False, "should refuse"
    except TrackerRunning:
        pass
    db = sqlite3.connect(d / "tracker.db")
    assert db.execute("SELECT SUM(runner) FROM grades").fetchone()[0] == 8
    db.close()


if __name__ == "__main__": run(globals())
