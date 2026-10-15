import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import gzip
import json
import tempfile
from tests._t import run
from tracker.importer import import_spike
from tracker.store import Store

T0 = 1792030000.0


def gz(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "at", encoding="utf-8") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows)


def pair(mc, m5):
    return {"dex": "pumpfun", "pair": f"P{mc}", "mc": mc, "tx": {"m5": {"buys": m5, "sells": 0}, "h1": {"buys": m5, "sells": 0}}}


def spike_dir():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    p = pathlib.Path(d.name)
    gz(p / "events" / "2026-10-15.jsonl.gz", [
        {"ev": "create", "ts": T0, "mint": "inst", "traderPublicKey": "C1", "solAmount": 85.005, "initialBuy": 7.9e8,
         "marketCapSol": 410.9, "name": "TikTok US", "symbol": "TT", "uri": "u"},
        {"ev": "migrate", "ts": T0 + 0.5, "mint": "inst", "pool": "pump-amm", "txType": "migrate"},
        {"ev": "create", "ts": T0 + 1, "mint": "busy", "traderPublicKey": "C2", "solAmount": 1.0, "marketCapSol": 29.0},
        {"ev": "create", "ts": T0 + 2, "mint": "quiet", "traderPublicKey": "C3", "solAmount": 0.0, "marketCapSol": 28.0},
    ])
    gz(p / "dex" / "2026-10-15.jsonl.gz", [
        {"mint": "busy", "cp": 1, "age": 60.0, "ts": T0 + 61, "ok": True, "pairs": [pair(3000, 12)]},
        {"mint": "quiet", "cp": 1, "age": 60.0, "ts": T0 + 62, "ok": True, "pairs": []},
        {"mint": "busy", "cp": 3, "age": 180.0, "ts": T0 + 181, "ok": True, "pairs": [pair(7000, 40)]},
        {"mint": "busy", "cp": 3, "age": 181.0, "ts": T0 + 182, "ok": True, "pairs": [pair(9000, 41)]},   # restart dup
    ])
    gz(p / "trades" / "2026-10-15.jsonl.gz", [
        {"mint": "busy", "created": T0 + 1, "fetched": T0 + 3601, "pages": 1, "complete": True, "err": None,
         "trades": [[int(T0) + 30, "W2", "s", "0.2", "100", "3e-08", "pump_amm", "tx2"],
                    [int(T0) + 5, "W1", "b", "0.5", "300", "2.8e-08", "pump", "tx1"]]},
    ])
    return d, p


def mk():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    return d, Store(pathlib.Path(d.name))


def q(s, sql):
    return s.db.execute(sql).fetchall()


def test_import_counts():
    sd, sp = spike_dir()
    d, s = mk()
    got = import_spike(s, sp, T0 + 3600)
    assert got == {"coins": 3, "migrations": 1, "snapshots": 3, "trade_rows": 1}
    assert s.coin("inst")["instant"] == 1 and s.coin("inst")["source"] == "spike"
    busy = s.coin("busy")
    assert busy["trades_saved"] == 2 and busy["x2_seen"] == 1 and busy["last_slot"] is None
    assert [tuple(r) for r in q(s, "SELECT kind, COUNT(*) FROM checkpoints WHERE mint='quiet' GROUP BY kind")] == \
        [("grade1m", 1), ("grade5m", 1)]
    s.flush()
    row = json.loads(gzip.open(next((pathlib.Path(d.name) / "trades").glob("*.gz")), "rt").readline())
    assert [t[0] for t in row["new"]] == [int(T0) + 5, int(T0) + 30]                  # oldest first
    assert [t[6] for t in row["new"]] == ["c", "a"] and row["new"][0][7] is None
    s.close()


def test_late_import_skips_1m_grading():
    sd, sp = spike_dir()
    d, s = mk()
    import_spike(s, sp, T0 + 17 * 3600)                     # past the 16.5 h window for 1-minute candles
    kinds = {r[0] for r in q(s, "SELECT kind FROM checkpoints WHERE mint='busy'")}
    assert kinds == {"grade5m"}
    s.close()


def test_import_twice_is_noop():
    sd, sp = spike_dir()
    d, s = mk()
    import_spike(s, sp, T0 + 3600)
    before = (q(s, "SELECT COUNT(*) FROM coins"), q(s, "SELECT COUNT(*) FROM checkpoints"), q(s, "SELECT COUNT(*) FROM wallets"))
    assert import_spike(s, sp, T0 + 3600) == {"coins": 0, "migrations": 0, "snapshots": 0, "trade_rows": 0}
    after = (q(s, "SELECT COUNT(*) FROM coins"), q(s, "SELECT COUNT(*) FROM checkpoints"), q(s, "SELECT COUNT(*) FROM wallets"))
    assert before == after and s.coin("busy")["trades_saved"] == 2
    s.close()


if __name__ == "__main__": run(globals())
