import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import gzip
import json
import tempfile
from tests._t import run
from tracker.store import Store
from tracker.trades import fetch_new_trades, fetch_reason, gate, in_sample, program_code, save_trades, slot_key, trade_job


def tr(slot, wallet="W", side="buy", ts=1792030000):
    return {"slotIndexId": f"{slot:018d}0000", "timestamp": f"2026-10-15T01:{slot % 60:02d}:00.000Z", "userAddress": wallet,
            "type": side, "amountSol": "0.5", "baseAmount": "1000.0", "priceSol": "0.0000000280", "program": "pump"}


class PagedHttp:
    """pages: list of (trades newest-first, hasMore)."""
    def __init__(self, pages): self.pages, self.calls = pages, []
    def get_json(self, url, params=None, timeout=20):
        self.calls.append(params)
        i = len(self.calls) - 1
        trades, more = self.pages[i]
        return 200, {"trades": trades, "pagination": {"nextCursor": f"cur{i + 1}", "hasMore": more}}


def coin(**kw):
    base = {"last_m5": 0, "migrated": None, "instant": 0, "trade_fetches": 0}
    return {**base, **kw}


def mk(**kw):
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    s = Store(pathlib.Path(d.name), **kw)
    s.add_coin({"mint": "m", "created": 1792029000.0})
    return d, s


def test_gate_cases():
    assert gate(coin(last_m5=40)) is True
    assert gate(coin(last_m5=3)) is False
    assert gate(coin(migrated=5.0)) is True
    assert gate(coin(migrated=5.0, instant=1)) is False
    assert gate(coin(trade_fetches=1, last_m5=1)) is False         # no "tracked" re-fetch any more
    assert gate(coin(last_m5=None)) is False


def test_fetch_stops_at_last_slot():
    h = PagedHttp([([tr(s) for s in range(10, 5, -1)], True), ([tr(s) for s in range(5, 0, -1)], True)])
    trades, complete, pages = fetch_new_trades(h, "m", 3)
    assert [slot_key(t["slotIndexId"]) for t in trades] == [4, 5, 6, 7, 8, 9, 10]
    assert complete is True and pages == 2
    assert h.calls[0]["cursor"] == "0" and h.calls[1]["cursor"] == "cur1"


def test_fetch_all_when_no_last_slot():
    h = PagedHttp([([tr(s) for s in range(3, 0, -1)], False)])
    trades, complete, pages = fetch_new_trades(h, "m", None)
    assert len(trades) == 3 and complete is True and pages == 1


def test_fetch_cap_marks_incomplete():
    h = PagedHttp([([tr(s) for s in range(10, 5, -1)], True)])
    trades, complete, pages = fetch_new_trades(h, "m", None, max_pages=1)
    assert complete is False and pages == 1 and len(trades) == 5


def test_fetch_error_page_incomplete():
    class Bad:
        def get_json(self, url, params=None, timeout=20): return 0, None
    assert fetch_new_trades(Bad(), "m", None) == ([], False, 1)


def test_save_trades_updates_coin():
    d, s = mk(clock=lambda: 1792030000.0)
    rows = [tr(7, "A"), tr(8, "B", "sell"), tr(9, "A")]
    assert save_trades(s, "m", 2, rows, True, 1, 1792030000.0) == 3
    c = s.coin("m")
    assert (c["last_slot"], c["trades_saved"], c["trade_fetches"]) == (9, 3, 1)
    s.flush()
    f = next((pathlib.Path(d.name) / "trades").glob("*.jsonl.gz"))
    row = json.loads(gzip.open(f, "rt", encoding="utf-8").readline())
    w = [t[1] for t in row["new"]]
    assert w[0] == w[2] != w[1]
    assert row["new"][1][2] == "s" and row["new"][0][6] == "c" and row["new"][0][7] == 7
    s.close()


def test_trade_job_low_disk():
    d, s = mk(disk_free_gb=lambda: 4.0)
    s.update_coin("m", last_m5=50)
    s.schedule("m", "trades", 10, 1.0)
    h = PagedHttp([])
    trade_job(s, h, "m", 10)
    assert h.calls == []
    assert s.db.execute("SELECT state FROM checkpoints").fetchone()[0] == 4
    s.append("events", {"still": "ok"}); s.flush()
    assert list((pathlib.Path(d.name) / "events").glob("*.jsonl.gz"))
    s.close()


def test_trade_job_gate_skips_quiet_coin():
    d, s = mk()
    s.update_coin("m", last_m5=2)
    s.schedule("m", "trades", 10, 1.0)
    trade_job(s, PagedHttp([]), "m", 10)
    assert s.db.execute("SELECT state FROM checkpoints").fetchone()[0] == 3
    s.close()



def test_trade_job_error_midway_saves_nothing():
    class HalfBad:
        def __init__(self): self.n = 0
        def get_json(self, url, params=None, timeout=20):
            self.n += 1
            if self.n == 1:
                return 200, {"trades": [tr(s) for s in range(10, 5, -1)], "pagination": {"nextCursor": "c1", "hasMore": True}}
            return 0, None
    d, s = mk(clock=lambda: 5000.0)
    s.update_coin("m", last_m5=50, last_slot=2)
    s.schedule("m", "trades", 10, 1.0, deadline=6000.0)
    trade_job(s, HalfBad(), "m", 10)
    c = s.coin("m")
    assert c["last_slot"] == 2 and c["trades_saved"] == 0      # nothing lost: the retry starts from slot 2
    assert tuple(s.db.execute("SELECT state, due FROM checkpoints").fetchone()) == (0, 5060.0)   # retried in 60 s
    s.close()



def test_slot_key_handles_both_id_formats():
    assert slot_key("0004572166510008620000") == 457216651000862            # 22 digits
    assert slot_key("00045695242800069100030304") == 456952428000691        # 26 digits: too big for SQLite as a whole
    assert slot_key("00045695242800069100030304") < slot_key("0004572166510008620000")


def test_save_trades_with_26_digit_ids():
    d, s = mk()
    t = {**tr(1), "slotIndexId": "00045695242800069100030304"}
    assert save_trades(s, "m", 2, [t], True, 1, 1792030000.0) == 1        # no OverflowError
    assert s.coin("m")["last_slot"] == 456952428000691
    s.close()


def test_program_codes():
    assert [program_code(p) for p in ("pump", "pump_amm", "pump-amm", "other")] == ["c", "a", "a", "other"]



def test_gate_threshold_is_30():
    assert gate(coin(last_m5=29)) is False and gate(coin(last_m5=30)) is True



def test_fetch_reason_at_10_min():
    inside = next(f"s{i}" for i in range(1000) if in_sample(f"s{i}"))
    outside = next(f"s{i}" for i in range(1000) if not in_sample(f"s{i}"))
    assert fetch_reason(coin(mint="x", last_m5=40), 10) == "busy"
    assert fetch_reason(coin(mint="x", migrated=5.0), 10) == "graduated"
    assert fetch_reason(coin(mint="x", last_m5=400, instant=1, migrated=1.0), 10) is None   # copycat instant coins
    assert fetch_reason(coin(mint=inside, peak_m5=60, last_m5=4), 10) == "sample"      # busy earlier, quiet now
    assert fetch_reason(coin(mint=outside, peak_m5=60, last_m5=4), 10) is None
    assert fetch_reason(coin(mint=inside, peak_m5=12, last_m5=4), 10) is None          # never busy: not a fake start
    assert fetch_reason(coin(mint="x", last_m5=3), 10) is None


def test_fetch_reason_at_60_min():
    inside = next(f"s{i}" for i in range(1000) if in_sample(f"s{i}"))
    assert fetch_reason(coin(mint="x", last_m5=40, trade_fetches=1), 60) == "busy"     # still busy: top-up
    assert fetch_reason(coin(mint="x", migrated=5.0, last_m5=3), 60) == "graduated"
    assert fetch_reason(coin(mint="x", migrated=5.0, last_m5=0), 60) is None           # graduated but dead
    assert fetch_reason(coin(mint="x", trade_fetches=1, last_m5=5), 60) is None        # quieter: no top-up
    assert fetch_reason(coin(mint=inside, peak_m5=60, last_m5=4), 60) is None          # sample only at 10 min


def test_sample_is_about_one_in_ten_and_stable():
    share = sum(in_sample(f"mint{i}") for i in range(5000)) / 5000
    assert 0.08 < share < 0.12
    assert in_sample("mint7") == in_sample("mint7")


def test_trade_job_tags_reason():
    d, s = mk(clock=lambda: 1792030000.0)
    s.update_coin("m", last_m5=50)
    s.schedule("m", "trades", 10, 1.0)
    trade_job(s, PagedHttp([([tr(3), tr(2)], False)]), "m", 10)
    s.flush()
    row = json.loads(gzip.open(next((pathlib.Path(d.name) / "trades").glob("*.gz")), "rt").readline())
    assert row["why"] == "busy" and row["age"] == 10
    s.close()


if __name__ == "__main__": run(globals())
