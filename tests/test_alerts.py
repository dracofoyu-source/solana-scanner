import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import sqlite3
import tempfile
from tests._t import run
from tracker.alerts import AlertBook

T0 = 1792200000.0


def book():
    d = tempfile.mkdtemp()
    return AlertBook(pathlib.Path(d) / "alerts.db")


def alert(mint="M1", try_id="H10a@T2", **kw):
    return {"mint": mint, "try_id": try_id, "freeze_id": "F1", "moment_min": 2, "created": T0, "due_ts": T0 + 120,
            "alert_ts": T0 + 151, "score": 0.0, "threshold": 0.0, "reasons": ["No other coin with this name in the last hour"],
            "row": {"same_name_1h": 0, "mc_usd": 9000}, **kw}


def _raises(fn):
    try:
        fn()
    except sqlite3.DatabaseError:
        return True
    return False


def test_one_alert_per_coin_per_try():
    b = book()
    assert b.add(alert()) is True
    assert b.add(alert(alert_ts=T0 + 400)) is False                # the same coin + try again: kept as first written
    assert b.add(alert(try_id="H11a@T2")) is True and b.add(alert(mint="M2")) is True
    rows = b.recent()
    assert len(rows) == 3
    first = [r for r in rows if r["mint"] == "M1" and r["try_id"] == "H10a@T2"][0]
    assert first["alert_ts"] == T0 + 151 and first["reasons"] == ["No other coin with this name in the last hour"]
    assert first["row"] == {"same_name_1h": 0, "mc_usd": 9000} and first["age_s"] == 151


def test_written_alerts_never_change():
    b = book()
    b.add(alert())
    db = b.db
    assert _raises(lambda: db.execute("UPDATE alerts SET score=5"))
    assert _raises(lambda: db.execute("UPDATE alerts SET alert_ts=1"))
    assert _raises(lambda: db.execute("UPDATE alerts SET reasons='[]'"))
    assert _raises(lambda: db.execute("DELETE FROM alerts"))
    assert b.recent()[0]["score"] == 0.0


def test_graded_once_and_only_the_grade():
    b = book()
    b.add(alert())
    aid = b.recent()[0]["id"]
    assert b.ungraded(T0 + 10**6)[0]["id"] == aid
    b.set_grade(aid, {"graded_ts": T0 + 90000, "entry_sol": 3e-8, "peak_x": 12.5, "runner": 1, "mins_to_10x": 40.0,
                      "p24_x": 2.0, "dip": 0.8, "coarse": 0, "grade_note": None})
    g = b.recent()[0]
    assert g["runner"] == 1 and g["peak_x"] == 12.5 and g["graded_ts"] == T0 + 90000
    assert _raises(lambda: b.set_grade(aid, {"graded_ts": T0 + 99999, "runner": 0}))     # graded once
    assert b.recent()[0]["runner"] == 1 and b.ungraded(T0 + 10**6) == []
    try:
        b.set_grade(aid, {"score": 3})
    except KeyError:
        pass
    else:
        raise AssertionError("set_grade wrote a non-grade field")


def test_ungraded_waits_for_its_time():
    """ungraded(launched_before): only coins launched before that time (the grader passes now - 25.5 h)."""
    b = book()
    b.add(alert())
    assert b.ungraded(T0) == []
    assert [r["mint"] for r in b.ungraded(T0 + 1)] == ["M1"]


def test_daily_counters():
    b = book()
    b.count("H10a@T2", "scored", 5, ts=T0)
    b.count("H10a@T2", "scored", 2, ts=T0 + 10)
    b.count("H10a@T2", "fired", ts=T0)
    b.count("H5@T2/1%", "not_live", 7, ts=T0)
    c = b.counts()
    day = AlertBook.day(T0)
    assert c[(day, "H10a@T2", "scored")] == 7 and c[(day, "H10a@T2", "fired")] == 1
    assert c[(day, "H5@T2/1%", "not_live")] == 7


def test_no_way_around_write_once():
    b = book()
    b.add(alert())
    cols = "mint, try_id, freeze_id, moment_min, created, due_ts, alert_ts, score"
    b.db.execute(f"INSERT OR REPLACE INTO alerts({cols}) VALUES('M1','H10a@T2','F1',2,0,0,0,99)")   # ignored
    first = b.recent()[0]
    assert len(b.recent()) == 1 and first["score"] == 0.0 and first["alert_ts"] == T0 + 151
    b.add(alert(mint="M2"))
    assert _raises(lambda: b.db.execute("UPDATE alerts SET id = 77 WHERE mint = 'M1'"))
    assert _raises(lambda: b.db.execute("UPDATE OR REPLACE alerts SET id = (SELECT id FROM alerts WHERE mint='M2') "
                                        "WHERE mint = 'M1'"))
    assert len(b.recent()) == 2
    assert _raises(lambda: b.add(alert(mint="M3", created=None)))                  # loud, never a silent skip
    assert _raises(lambda: b.db.execute("UPDATE alerts SET runner = 1 WHERE mint = 'M1'"))   # a grade without its time
    for bad in ({}, {"runner": 1}):
        try:
            b.set_grade(first["id"], bad)
        except ValueError:
            pass
        else:
            raise AssertionError("set_grade accepted a grade without graded_ts")


def test_rows_stored_as_plain_json():
    import numpy as np
    b = book()
    b.add(alert(row={"a": np.float64(1.5), "b": float("nan"), "c": np.int64(3), "d": np.bool_(True), "e": float("inf"),
                     "f": None}))
    raw = b.db.execute("SELECT row FROM alerts").fetchone()[0]
    assert "NaN" not in raw and "Infinity" not in raw
    assert b.recent()[0]["row"] == {"a": 1.5, "b": None, "c": 3, "d": True, "e": None, "f": None}


def test_survives_reopening():
    d = tempfile.mkdtemp()
    p = pathlib.Path(d) / "alerts.db"
    AlertBook(p).add(alert())
    b2 = AlertBook(p)
    assert len(b2.recent()) == 1 and _raises(lambda: b2.db.execute("DELETE FROM alerts"))


if __name__ == "__main__": run(globals())
