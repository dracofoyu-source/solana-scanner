"""Candle-only facts read from the tracker's database (discord_bot/trackerdb.py): read-only, never changes it."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import sqlite3
import tempfile
from tests._t import run
from discord_bot.trackerdb import TrackerDB

T = 1_800_000_000.0


def make_db(rows):
    path = pathlib.Path(tempfile.mkdtemp()) / "tracker.db"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE coins(mint TEXT PRIMARY KEY, created REAL, creator TEXT, name TEXT, symbol TEXT, "
               "migrated REAL)")
    db.executemany("INSERT INTO coins VALUES(?,?,?,?,?,?)", rows)
    db.commit()
    db.close()
    return path


ROWS = [("ME", T - 900, "dev1", "Moon Dog", "MDOG", T - 300),
        ("A", T - 3000, "dev1", "Other", "OTH", None), ("B", T - 80000, "dev1", "x", "x", None),
        ("OLD", T - 90000, "dev1", "y", "y", None),                     # more than 24 h ago: not counted
        ("C1", T - 1200, "dev2", "MOON-DOG!", "MD2", None),               # same name once normalised
        ("C2", T - 600, "dev3", "Something", "mdog", None),               # same ticker
        ("C3", T - 4000, "dev4", "Moon Dog", "MDOG", None)]               # same name but over an hour ago


def test_facts():
    db = TrackerDB(make_db(ROWS))
    f = db.facts("ME", T)
    assert f["seen"] and f["created"] == T - 900 and f["graduated_at"] == T - 300
    assert f["creator_launches_24h"] == 3 and f["same_name_1h"] == 2
    assert db.facts("UNKNOWN", T) == {"seen": False}


def test_missing_or_broken_db_is_none():
    assert TrackerDB(pathlib.Path(tempfile.mkdtemp()) / "nope.db").facts("ME", T) is None
    bad = pathlib.Path(tempfile.mkdtemp()) / "tracker.db"
    bad.write_bytes(b"not a database")
    assert TrackerDB(bad).facts("ME", T) is None


def test_read_only():
    path = make_db(ROWS)
    before = path.read_bytes()
    TrackerDB(path).facts("ME", T)
    TrackerDB(path).launch("ME")
    assert path.read_bytes() == before


def test_launch_for_the_bundle_check():
    db = TrackerDB(make_db(ROWS))
    assert db.launch("ME") == (T - 900, "dev1") and db.launch("UNKNOWN") is False
    assert TrackerDB(pathlib.Path(tempfile.mkdtemp()) / "nope.db").launch("ME") is None


def test_initial_buy():
    path = pathlib.Path(tempfile.mkdtemp()) / "tracker.db"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE coins(mint TEXT PRIMARY KEY, created REAL, creator TEXT, initial_buy REAL)")
    db.executemany("INSERT INTO coins VALUES(?,?,?,?)", [("A", T, "d", 35209187.471), ("B", T, "d", None)])
    db.commit()
    db.close()
    t = TrackerDB(path)
    assert t.initial_buy("A") == 35209187.471 and t.initial_buy("B") is None and t.initial_buy("X") is None
    assert TrackerDB(pathlib.Path(tempfile.mkdtemp()) / "nope.db").initial_buy("A") is None


if __name__ == "__main__": run(globals())
