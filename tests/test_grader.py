import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import random
import tempfile
from tests._t import run
from tracker.grader import audit_job, audit_mints, grade, grade1m_job, grade5m_job, is_candidate, parse_candles
from tracker.store import Store


def flat(ts_list, price=1.0):
    return [[t, price, price, price, price] for t in ts_list]


def test_runner_from_2min():
    c1m = flat(range(0, 601, 60)) + [[1200, 1.0, 12.0, 1.0, 1.0]]
    g = grade(2, 0, c1m, [])
    assert g["entry"] == 1.0 and g["runner"] == 1 and g["mins_to_10x"] == 18.0 and g["coarse"] == 0
    assert g["peak"] == 12.0 and g["dip"] == 1.0 and g["p24"] == 1.0 and g["alertable"] == 1


def test_not_runner():
    c1m = flat(range(0, 601, 60)) + [[1200, 1.0, 9.0, 0.5, 0.2]]
    g = grade(2, 0, c1m, [])
    assert g["runner"] == 0 and g["mins_to_10x"] is None and g["dip"] == 0.5 and abs(g["p24"] - 0.2) < 1e-9


def test_not_alertable():
    assert grade(5, 0, flat([400, 460]), []) is None


def test_peak_only_in_5m_tail():
    c1m = flat(range(0, 57541, 60))
    assert len(c1m) == 960
    c5m = flat(range(0, 70201, 300))
    c5m[-1] = [70200, 1.0, 11.0, 1.0, 1.0]
    g = grade(2, 0, c1m, c5m)
    assert g["runner"] == 1 and g["coarse"] == 0


def test_beyond_24h_ignored():
    c1m = flat(range(0, 57541, 60))
    c5m = flat(range(0, 90001, 300))
    c5m[-1] = [90000, 1.0, 11.0, 1.0, 1.0]
    assert grade(2, 0, c1m, c5m)["runner"] == 0


def test_coarse_when_no_1m():
    c5m = [[0, 1.0, 1.0, 1.0, 2.0], [300, 2.0, 30.0, 2.0, 2.0]]
    g = grade(2, 0, [], c5m)
    assert g["coarse"] == 1 and g["entry"] == 2.0 and g["runner"] == 1


def test_parse_candles():
    rows = [{"timestamp": 120000, "open": "1", "high": "3", "low": "0.5", "close": "2", "volume": "9"},
            {"timestamp": 60000, "open": "1", "high": "1", "low": "1", "close": "1", "volume": "1"}]
    assert parse_candles(rows) == [(60.0, 1.0, 1.0, 1.0, 1.0), (120.0, 1.0, 3.0, 0.5, 2.0)]


def test_is_candidate():
    base = {"migrated": None, "trades_saved": 0, "x2_seen": 0}
    assert is_candidate({**base, "migrated": 5.0})
    assert is_candidate({**base, "trades_saved": 3})
    assert is_candidate({**base, "x2_seen": 1})
    assert not is_candidate(base)


class CandleHttp:
    def __init__(self, ts_list): self.ts, self.calls = ts_list, []
    def get_json(self, url, params=None, timeout=20):
        self.calls.append(params)
        return 200, [{"timestamp": t * 1000, "open": "1", "high": "1", "low": "1", "close": "1"} for t in self.ts]


def mk(**coin):
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    s = Store(pathlib.Path(d.name))
    s.add_coin({"mint": "m", "created": 0.0, **coin})
    return d, s


def test_grade1m_job_caches_candles():
    d, s = mk(trades_saved=1)
    s.schedule("m", "grade1m", 900, 54000.0)
    h = CandleHttp(range(0, 3601, 60))
    grade1m_job(s, h, "m")
    assert h.calls[0]["interval"] == "1m" and h.calls[0]["limit"] == 1000 and h.calls[0]["currency"] == "SOL"
    assert len(s.get_candles1m("m")) == 61
    assert s.db.execute("SELECT state FROM checkpoints").fetchone()[0] == 2
    s.close()


def test_grade1m_job_skips_non_candidate():
    d, s = mk()
    s.schedule("m", "grade1m", 900, 54000.0)
    h = CandleHttp([])
    grade1m_job(s, h, "m")
    assert h.calls == [] and s.db.execute("SELECT state FROM checkpoints").fetchone()[0] == 3
    s.close()


def test_grade5m_job_writes_grades():
    d, s = mk(trades_saved=1)
    s.put_candles1m("m", flat(range(0, 3601, 60)))
    s.schedule("m", "grade5m", 1470, 88200.0)
    grade5m_job(s, CandleHttp(range(0, 86401, 300)), "m")
    assert s.db.execute("SELECT COUNT(*) FROM grades WHERE mint='m' AND coarse=0").fetchone()[0] == 6
    assert s.coin("m")["graded"] == 1 and s.get_candles1m("m") is None
    s.close()


def test_audit_mints_and_job():
    d, s = mk()                                     # "m": created 0, not a candidate
    s.add_coin({"mint": "cand", "created": 0.0, "trades_saved": 2})
    s.add_coin({"mint": "young", "created": 200000.0})
    now = 30 * 3600.0
    assert audit_mints(s, 10, now, rng=random.Random(1)) == ["m"]
    audit_job(s, CandleHttp(range(0, 86401, 300)), "m")
    row = s.db.execute("SELECT audit, coarse FROM grades WHERE mint='m' AND moment=2").fetchone()
    assert tuple(row) == (1, 1)
    s.close()


if __name__ == "__main__": run(globals())
