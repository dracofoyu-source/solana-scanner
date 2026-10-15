import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import json
import tempfile
from tests._t import run
from tracker.feed import Feed, parse_event, schedule_coin
from tracker.store import Store

FIX = pathlib.Path(__file__).parent / "fixtures"
CREATE = json.loads((FIX / "create.json").read_text(encoding="utf-8"))
MIGRATE = json.loads((FIX / "migrate.json").read_text(encoding="utf-8"))


def mk():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    return d, Store(pathlib.Path(d.name))


def count(s, kind=None):
    q = "SELECT COUNT(*) FROM checkpoints" + (" WHERE kind=?" if kind else "")
    return s.db.execute(q, (kind,) if kind else ()).fetchone()[0]


def test_parse_create_fixture():
    kind, row = parse_event(CREATE, 1000.0)
    assert kind == "create"
    assert row["mint"] == CREATE["mint"] and row["created"] == 1000.0
    assert row["creator"] == CREATE["traderPublicKey"]
    assert row["sol_amount"] == CREATE["solAmount"] and row["mc_sol"] == CREATE["marketCapSol"]
    assert row["initial_buy"] == CREATE["initialBuy"] and row["instant"] == 0


def test_parse_instant_create():
    kind, row = parse_event({**CREATE, "solAmount": 85.005}, 1000.0)
    assert row["instant"] == 1


def test_parse_migrate_and_ack():
    kind, row = parse_event(MIGRATE, 2000.0)
    assert kind == "migrate" and row["mint"] == MIGRATE["mint"] and row["ts"] == 2000.0
    assert parse_event({"message": "Successfully subscribed to token creation events."}, 1.0) is None
    assert parse_event({"weird": 1}, 1.0) == ("other", {"weird": 1})


def test_schedule_coin_counts_and_deadlines():
    d, s = mk()
    schedule_coin(s, {"mint": "m", "created": 1000.0})
    assert (count(s, "dex"), count(s, "trades"), count(s, "grade1m"), count(s, "grade5m")) == (12, 2, 1, 1)
    due, dl = s.db.execute("SELECT due, deadline FROM checkpoints WHERE kind='trades' AND age_min=10").fetchone()
    assert (due, dl) == (1640.0, 2540.0)               # one full grab at 10 min (+40 s), 15 min to get it done
    assert [r[0] for r in s.db.execute("SELECT age_min FROM checkpoints WHERE kind='trades' ORDER BY age_min")] == [10, 60]
    assert s.db.execute("SELECT deadline FROM checkpoints WHERE kind='grade1m'").fetchone()[0] == 1000 + 16.5 * 3600
    s.close()


def test_schedule_only_some_kinds():
    d, s = mk()
    schedule_coin(s, {"mint": "m", "created": 1000.0}, kinds=("grade1m", "grade5m"))
    assert count(s) == 2
    s.close()


def test_duplicate_create_schedules_once():
    d, s = mk()
    f = Feed(s, log=lambda *a: None)
    f.handle(CREATE, 1000.0); f.handle(CREATE, 1001.0)
    assert count(s) == 16 and f.stats["created"] == 1
    f.handle(MIGRATE, 1002.0)
    assert f.stats["migrated"] == 1
    s.close()



def test_reconnect_after_silence_records_gap():
    d, s = mk()
    f = Feed(s, log=lambda *a: None)
    f.on_connected(50.0)                               # first connect: nothing to compare with
    f.handle(CREATE, 100.0)
    f.on_connected(700.0)                              # silent from 100 to 700 (PC asleep / feed stalled)
    f.handle({**CREATE, "mint": "other"}, 705.0)
    f.on_connected(710.0)                              # a quick reconnect: no gap
    assert [tuple(g) for g in s.db.execute("SELECT start, end, reason FROM gaps")] == [(100.0, 700.0, "feed")]
    s.close()


if __name__ == "__main__": run(globals())
