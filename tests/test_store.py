import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import gzip
import json
import sqlite3
import tempfile
import time
from datetime import datetime, timezone
from tests._t import run
from tracker.store import Store


def mk(**kw):
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    return d, Store(pathlib.Path(d.name), **kw)


def coin(mint, created=100.0, **extra):
    return {"mint": mint, "created": created, "creator": "C", "name": "N", "symbol": "S", "uri": "u",
            "initial_buy": 1.0, "sol_amount": 0.5, "mc_sol": 28.0, **extra}


def test_add_coin_twice_is_one_row():
    d, s = mk()
    assert s.add_coin(coin("m1")) is True
    assert s.add_coin({**coin("m1"), "name": "other"}) is False
    assert s.coin("m1")["name"] == "N"
    s.close()


def test_mark_migrated_instant():
    d, s = mk()
    s.add_coin(coin("a", 100.0)); s.add_coin(coin("b", 100.0))
    s.mark_migrated("a", 103.0); s.mark_migrated("b", 700.0)
    s.mark_migrated("unknown", 50.0)                  # a coin launched before we started: ignored, no error
    assert s.coin("a")["instant"] == 1 and s.coin("a")["migrated"] == 103.0
    assert s.coin("b")["instant"] == 0
    s.close()


def test_take_due_marks_queued_and_requeue():
    d, s = mk()
    for age, due in ((1, 10.0), (2, 20.0), (3, 999.0)):
        s.schedule("m", "dex", age, due)
    got = s.take_due("dex", 50.0, 10)
    assert [r["due"] for r in got] == [10.0, 20.0]
    assert s.take_due("dex", 50.0, 10) == []
    assert s.peek_due("dex", 50.0) == (0, None)
    assert s.requeue_queued() == 2
    assert s.peek_due("dex", 50.0) == (2, 10.0)
    assert len(s.take_due("dex", 50.0, 10)) == 2
    s.close()


def test_schedule_is_idempotent():
    d, s = mk()
    s.schedule("m", "trades", 2, 5.0, 300.0); s.schedule("m", "trades", 2, 9.0)
    rows = s.take_due("trades", 100.0, 10)
    assert len(rows) == 1 and rows[0]["deadline"] == 300.0
    s.close()


def test_skip_rest():
    d, s = mk()
    for a in (60, 120, 240):
        s.schedule("m", "dex", a, a * 60.0)
    s.skip_rest("m", "dex", 60)
    assert s.peek_due("dex", 10 ** 9) == (1, 3600.0)   # only the 60-min row is still pending
    s.close()


def test_wallet_ids_stable():
    d, s = mk()
    a, b, a2 = s.wallet_ids(["A", "B", "A"])
    assert a == a2 and a != b
    assert s.wallet_ids(["B"]) == [b]
    s.close()


def test_candles1m_roundtrip():
    d, s = mk()
    c = [[1.0, 2.0, 3.0, 0.5, 2.5], [61.0, 2.5, 2.6, 2.4, 2.4]]
    s.put_candles1m("m", c)
    assert s.get_candles1m("m") == c
    s.drop_candles1m("m")
    assert s.get_candles1m("m") is None
    s.close()


def test_append_flush_reads_back():
    d, s = mk(clock=lambda: 1792030000.0)
    s.append("events", {"a": 1}); s.append("events", {"b": 2})
    s.flush()
    day = datetime.fromtimestamp(1792030000.0, timezone.utc).strftime("%Y-%m-%d")
    path = pathlib.Path(d.name) / "events" / f"{day}.jsonl.gz"
    with gzip.open(path, "rt", encoding="utf-8") as f:
        assert [json.loads(x) for x in f] == [{"a": 1}, {"b": 2}]
    s.close()


def test_disk_guard():
    d, s = mk(disk_free_gb=lambda: 4.9)
    assert s.disk_ok() is False
    s.close()
    d2, s2 = mk(disk_free_gb=lambda: 5.0)
    assert s2.disk_ok() is True
    s2.close()


def test_grade_and_prune():
    d, s = mk()
    s.put_grade("m", 2, {"alertable": 1, "entry": 1.0, "peak": 12.0, "runner": 1, "mins_to_10x": 18.0,
                         "dip": 0.9, "p24": 0.1, "coarse": 0, "graduated": 0, "instant": 0})
    s.schedule("m", "dex", 1, 10.0); s.finish("m", "dex", 1, 2)
    s.schedule("m", "dex", 2, 10.0)                   # still pending: never pruned
    assert s.prune(100.0) == 1
    assert s.peek_due("dex", 100.0) == (1, 10.0)
    s.close()



class FlakyDb:
    """Wraps a sqlite3 connection; the first executemany fails like a locked database."""
    def __init__(self, db): self._db, self.fail = db, 1
    def __getattr__(self, name): return getattr(self._db, name)
    def executemany(self, *a):
        if self.fail:
            self.fail = 0
            raise sqlite3.OperationalError("database is locked")
        return self._db.executemany(*a)


def test_take_due_recovers_after_failed_transaction():
    d, s = mk()
    s.schedule("m", "dex", 1, 10.0)
    s.db = FlakyDb(s.db)
    try:
        s.take_due("dex", 50.0, 10)
        raise AssertionError("expected the simulated lock error")
    except sqlite3.OperationalError:
        pass
    assert len(s.take_due("dex", 50.0, 10)) == 1          # not "cannot start a transaction within a transaction"
    assert s.wallet_ids(["A"]) == [1]
    s.db = s.db._db
    s.close()



def test_old_db_gets_new_column():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    old = sqlite3.connect(pathlib.Path(d.name) / "tracker.db")
    old.execute("CREATE TABLE coins(mint TEXT PRIMARY KEY, created REAL, last_m5 INTEGER)")
    old.execute("INSERT INTO coins VALUES('m', 1.0, 7)"); old.commit(); old.close()
    s = Store(pathlib.Path(d.name))
    assert s.coin("m")["peak_m5"] == 7               # seeded from the last snapshot so the early peak isn't lost
    s.close()
    s = Store(pathlib.Path(d.name))                  # second start: nothing to add, values kept
    s.update_coin("m", peak_m5=9)
    assert s.coin("m")["peak_m5"] == 9 and s.coin("m")["last_m5"] == 7
    s.close()


def test_skip_obsolete_ages():
    d, s = mk()
    for a in (2, 5, 10, 60):
        s.schedule("m", "trades", a, a * 60.0)
    s.take_due("trades", 200.0, 10)                        # ages 2 left "queued"
    assert s.skip_obsolete("trades", [10, 60]) == 2
    assert dict(s.db.execute("SELECT age_min, state FROM checkpoints").fetchall()) == {2: 5, 5: 5, 10: 0, 60: 0}
    s.close()



def test_new_snaps_column_seeded_from_checkpoints():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    old = sqlite3.connect(pathlib.Path(d.name) / "tracker.db")
    old.execute("CREATE TABLE coins(mint TEXT PRIMARY KEY, created REAL, last_m5 INTEGER)")
    old.execute("CREATE TABLE checkpoints(mint TEXT, kind TEXT, age_min REAL, due REAL, deadline REAL, state INTEGER DEFAULT 0, "
                "PRIMARY KEY(mint, kind, age_min))")
    old.execute("INSERT INTO coins VALUES('m', 1.0, 7)")
    old.executemany("INSERT INTO checkpoints(mint, kind, age_min, due, state) VALUES('m','dex',?,?,?)",
                    [(1, 60.0, 2), (3, 180.0, 2), (5, 300.0, 0)])
    old.commit(); old.close()
    s = Store(pathlib.Path(d.name))
    assert s.coin("m")["snaps"] == 2
    s.close()



def _old_db(path, coins, per_coin):
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE coins(mint TEXT PRIMARY KEY, created REAL, last_m5 INTEGER)")
    old.execute("CREATE TABLE checkpoints(mint TEXT, kind TEXT, age_min REAL, due REAL, deadline REAL, state INTEGER DEFAULT 0, "
                "PRIMARY KEY(mint, kind, age_min))")
    old.execute("CREATE INDEX ck_due ON checkpoints(kind, state, due)")
    old.executemany("INSERT INTO coins VALUES(?, 1.0, 0)", [(f"c{i}",) for i in range(coins)])
    old.executemany("INSERT INTO checkpoints(mint, kind, age_min, due, state) VALUES(?, 'dex', ?, ?, 2)",
                    [(f"c{i}", a, float(i * 100 + a)) for i in range(coins) for a in range(per_coin)])
    old.commit(); old.close()


def test_snaps_seeding_is_fast_on_a_real_sized_db():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    _old_db(pathlib.Path(d.name) / "tracker.db", 3000, 50)          # 150,000 checkpoint rows, like the live DB
    t = time.time()
    s = Store(pathlib.Path(d.name))
    took = time.time() - t
    assert s.coin("c7")["snaps"] == 50
    assert took < 3, f"upgrade took {took:.1f}s"
    s.close()


def test_snaps_seeded_once_even_if_column_already_exists():
    # the live DB got the column, then the slow seeding was interrupted: seed on the next start, then never again
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    _old_db(pathlib.Path(d.name) / "tracker.db", 3, 4)
    raw = sqlite3.connect(pathlib.Path(d.name) / "tracker.db")
    raw.execute("ALTER TABLE coins ADD COLUMN snaps INTEGER DEFAULT 0"); raw.commit(); raw.close()
    s = Store(pathlib.Path(d.name))
    assert s.coin("c1")["snaps"] == 4
    s.update_coin("c1", snaps=9)                                     # live counting continues
    s.close()
    s = Store(pathlib.Path(d.name))
    assert s.coin("c1")["snaps"] == 9                                # not re-seeded
    s.close()


def test_listen_flushes_then_hears_everything_after():
    """listen() = flush the day files + add the listener + 'now', all under the lock: what came before is in the
    files, what comes after reaches the listener -- nothing in between is lost or heard twice."""
    d, s = mk(clock=lambda: 1792030000.0)
    s.append("snapshots", {"mint": "early", "ts": 1.0})
    heard = []
    now = s.listen(lambda kind, x: heard.append((kind, x)))
    assert now == 1792030000.0 and heard == []
    day = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")
    with gzip.open(pathlib.Path(d.name) / "snapshots" / f"{day}.jsonl.gz", "rt", encoding="utf-8") as f:
        assert [json.loads(l)["mint"] for l in f] == ["early"]        # flushed before listening
    assert s.add_coin(coin("m1")) is True and s.add_coin(coin("m1")) is False   # a repeat create: no second launch
    s.append("snapshots", {"mint": "m1", "ts": 2.0})
    s.append("trades", {"mint": "m1", "age": 10, "fetched": 3.0, "new": []})
    s.append("candles", {"mint": "m1", "interval": "5m", "fetched": 4.0, "candles": []})
    s.append("events", {"ev": "create"})                                # not a live event
    s.put_grade("m1", 2, {"runner": 1, "audit": 0})
    s.finish("m1", "trades", 10, 3)
    s.finish("m1", "dex", 2, 2)
    s.finish("m1", "grade5m", 1530, 2)                                  # not a live checkpoint
    kinds = [k for k, _ in heard]
    assert kinds == ["launch", "snapshots", "trades", "candles", "grade", "settled", "settled"], kinds
    assert heard[0][1]["mint"] == "m1" and heard[4][1] == {"mint": "m1", "moment": 2, "runner": 1, "audit": 0,
                                                           "at": 1792030000.0}
    assert heard[5][1] == {"mint": "m1", "kind": "trades", "age": 10, "state": 3}
    assert heard[6][1] == {"mint": "m1", "kind": "dex", "age": 2, "state": 2}
    s.close()


def test_stale_snapshots_dropped_are_announced():
    d, s = mk()
    for a in (1, 2):
        s.schedule("m1", "dex", a, 100.0 + 60 * a)
    heard = []
    s.listen(lambda kind, x: heard.append(x))
    assert s.drop_stale("dex", 10_000.0, 60, 0.5) == 2
    assert sorted((x["age"], x["state"], x["kind"]) for x in heard) == [(1, 4, "dex"), (2, 4, "dex")]
    s.close()


def test_first_graduation_stays():
    """A second migrate event for the same coin (seen for old tokens) no longer moves its graduation time; only the
    first one is announced."""
    d, s = mk()
    heard = []
    s.listen(lambda kind, x: heard.append((kind, x)))
    s.add_coin(coin("a", 100.0))
    s.mark_migrated("a", 103.0)
    s.mark_migrated("a", 900.0)
    s.mark_migrated("unknown", 50.0)
    c = s.coin("a")
    assert c["migrated"] == 103.0 and c["instant"] == 1
    migr = [x for k, x in heard if k == "migrate"]
    assert len(migr) == 1 and migr[0]["migrated"] == 103.0 and migr[0]["instant"] == 1
    s.close()


def test_a_failing_listener_never_breaks_the_store():
    d, s = mk()
    s.listen(lambda kind, x: 1 / 0)
    assert s.add_coin(coin("m1")) is True
    s.append("snapshots", {"mint": "m1", "ts": 2.0})
    assert s.coin("m1")["mint"] == "m1"
    s.close()


def test_unlisten():
    d, s = mk()
    heard = []
    fn = lambda kind, x: heard.append(kind)                             # noqa: E731
    s.listen(fn)
    s.unlisten(fn)
    s.add_coin(coin("m1"))
    assert heard == []
    s.close()


def test_checkpoint_state():
    d, s = mk()
    assert s.checkpoint_state("M", "grade5m") is None                # never scheduled (or pruned)
    s.schedule("M", "grade5m", 1530, 100.0)
    assert s.checkpoint_state("M", "grade5m") == 0
    s.take_due("grade5m", 200.0, 10)
    assert s.checkpoint_state("M", "grade5m") == 1
    s.finish("M", "grade5m", 1530, 3)
    assert s.checkpoint_state("M", "grade5m") == 3 and s.checkpoint_state("M", "grade1m") is None
    s.close()


def test_ten_minute_snapshot_columns():
    """Owner 20 Oct: the 10-minute download decision keeps the coin's 10-minute snapshot (m5_at10, peak_at10). A new
    database has them; an existing one gets them in place, empty (old rows fall back to last_m5 / peak_m5)."""
    d, s = mk()
    s.add_coin(coin("m1"))
    assert (s.coin("m1")["m5_at10"], s.coin("m1")["peak_at10"]) == (None, None)
    s.update_coin("m1", m5_at10=12, peak_at10=40)
    assert (s.coin("m1")["m5_at10"], s.coin("m1")["peak_at10"]) == (12, 40)
    s.close()
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    old = sqlite3.connect(pathlib.Path(d.name) / "tracker.db")
    old.execute("CREATE TABLE coins(mint TEXT PRIMARY KEY, created REAL, last_m5 INTEGER, peak_m5 INTEGER)")
    old.execute("INSERT INTO coins VALUES('m', 1.0, 7, 9)"); old.commit(); old.close()
    s = Store(pathlib.Path(d.name))
    c = s.coin("m")
    assert (c["m5_at10"], c["peak_at10"], c["last_m5"], c["peak_m5"]) == (None, None, 7, 9)
    s.update_coin("m", m5_at10=3, peak_at10=9)
    s.close()
    s = Store(pathlib.Path(d.name))                  # second start: nothing to add, values kept
    assert (s.coin("m")["m5_at10"], s.coin("m")["peak_at10"]) == (3, 9)
    s.close()


if __name__ == "__main__": run(globals())
