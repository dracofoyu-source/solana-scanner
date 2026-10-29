import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import json
import tempfile
from tests._t import run
from tracker.feed import Feed, PumpDevFeed, parse_event, pumpdev_to_portal, schedule_coin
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


SOL = "So11111111111111111111111111111111111111112"
PD_CREATE = {"signature": "sig1", "mint": "PDmint1pump", "traderPublicKey": "creator1", "txType": "create",
             "quoteMint": SOL, "quoteAmount": 0.5, "marketCapQuote": 28.4, "name": "Dog", "symbol": "DOG",
             "uri": "https://x/meta.json", "initialBuy": 17000000.0, "initialQuoteAmount": 0.5}


def test_pumpdev_create_maps_to_portal_shape():
    p = pumpdev_to_portal(PD_CREATE)
    kind, row = parse_event(p, 1000.0)
    assert kind == "create" and row["mint"] == "PDmint1pump" and row["creator"] == "creator1"
    assert row["sol_amount"] == 0.5 and row["mc_sol"] == 28.4 and row["instant"] == 0 and row["initial_buy"] == 17e6
    assert pumpdev_to_portal({"data": PD_CREATE}) == p             # some messages come wrapped in "data"
    _, row = parse_event(pumpdev_to_portal({**PD_CREATE, "quoteAmount": 85.0}), 1.0)
    assert row["instant"] == 1


def test_pumpdev_other_quote_never_instant_from_its_amount():
    p = pumpdev_to_portal({**PD_CREATE, "quoteMint": "pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn", "quoteAmount": 5000})
    _, row = parse_event(p, 1.0)
    assert row["sol_amount"] is None and row["mc_sol"] is None and row["instant"] == 0


def test_pumpdev_pool_and_noise():
    assert pumpdev_to_portal({"txType": "create_pool", "mint": "M", "pool": "P", "source": "pumpswap"})["txType"] == "migrate"
    assert pumpdev_to_portal({"txType": "create_pool", "mint": "M", "source": "raydium"}) is None
    for d in ({"message": "connected"}, [1], {"txType": "create"}, {"txType": "buy", "mint": "M"}, "x"):
        assert pumpdev_to_portal(d) is None


def test_two_feeds_store_a_coin_once_and_tag_pumpdevs_own():
    d, s = mk()
    pp, pd = Feed(s, log=lambda *a: None), PumpDevFeed(s, log=lambda *a: None)
    pp.handle(CREATE, 1000.0)
    pd.handle({**PD_CREATE, "mint": CREATE["mint"]}, 1000.4)      # PumpPortal had it first: a duplicate
    pd.handle(PD_CREATE, 1001.0)                                    # only PumpDev sent this one
    pp.handle({**CREATE, "mint": "PDmint1pump"}, 1001.5)            # ... and PumpPortal's late copy is ignored
    assert pp.stats["created"] == 1 and pd.stats == {"created": 1, "dup": 1, "migrated": 0, "reconnects": 0}
    src = dict(s.db.execute("SELECT mint, source FROM coins"))
    assert src == {CREATE["mint"]: "live", "PDmint1pump": "live"}   # PumpPortal sent both: ordinary coins
    assert s.coin("PDmint1pump")["created"] == 1001.0 and s.coin(CREATE["mint"])["created"] == 1000.0
    assert count(s) == 32                                           # each coin fully scheduled once
    due = s.db.execute("SELECT due FROM checkpoints WHERE mint='PDmint1pump' AND kind='trades' AND age_min=10")
    assert due.fetchone()[0] == 1001.0 + 640                        # timed from PumpDev's first sight
    pd.handle({**PD_CREATE, "mint": "only-pumpdev"}, 1002.0)        # PumpPortal never sends this one:
    assert s.coin("only-pumpdev")["source"] == "pumpdev"            # snapshots only, no pump.fun downloads
    assert [r[0] for r in s.db.execute("SELECT DISTINCT kind FROM checkpoints WHERE mint='only-pumpdev'")] == ["dex"]
    assert count(s) == 44
    pd.handle({"txType": "create_pool", "mint": "PDmint1pump", "pool": "P", "source": "pumpswap"}, 1500.0)
    pp.handle({**MIGRATE, "mint": "PDmint1pump"}, 1501.0)           # the first graduation time wins
    assert s.coin("PDmint1pump")["migrated"] == 1500.0 and pd.stats["migrated"] == 1
    s.flush()
    ev = [json.loads(x) for p in (pathlib.Path(d.name) / "events").glob("*.jsonl.gz")
          for x in __import__("gzip").open(p, "rt", encoding="utf-8")]
    assert sum(1 for e in ev if e.get("source") == "pumpdev") == 4  # its 3 creates (1 a duplicate) + 1 graduation
    s.close()


if __name__ == "__main__": run(globals())
