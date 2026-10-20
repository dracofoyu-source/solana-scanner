import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import random
import tempfile
from tests._t import run
from tracker.grader import (audit_job, audit_mints, grade, grade1m_job, grade5m_job, is_candidate, parse_candles,
                            price_lists_disagree)
from tracker.store import Store


def flat(ts_list, price=1.0):
    return [[t, price, price, price, price] for t in ts_list]


def test_runner_from_2min():
    # owner, 20 Oct: the 10x must be HELD -- on two candles in a row
    c1m = flat(range(0, 601, 60)) + [[1200, 1.0, 12.0, 1.0, 11.0], [1260, 11.0, 13.0, 10.0, 11.0]]
    g = grade(2, 0, c1m, [])
    assert g["entry"] == 1.0 and g["runner"] == 1 and g["mins_to_10x"] == 18.0 and g["coarse"] == 0
    assert g["peak"] == 12.0 and g["dip"] == 1.0 and g["p24"] == 11.0 and g["alertable"] == 1


def test_one_candle_spike_is_not_a_runner():
    # seen 20 Oct: a third of the "runners" were one candle jumping 10x-4,000x and falling straight back
    c1m = flat(range(0, 601, 60)) + [[1200, 1.0, 40.0, 1.0, 4.0], [1260, 4.0, 5.0, 0.5, 0.6]]
    g = grade(2, 0, c1m, [])
    assert g["runner"] == 0 and g["mins_to_10x"] is None
    assert g["peak"] == 5.0                          # the best price it held on two candles in a row


def test_dust_wicks_far_above_open_and_close_dont_count():
    # tiny trades print tops 50x-500x above where the candle opened and closed: a top counts at most 3x those
    c1m = flat(range(0, 601, 60)) + [[1200, 1.0, 50.0, 1.0, 1.0], [1260, 1.0, 60.0, 1.0, 1.0]]
    g = grade(2, 0, c1m, [])
    assert g["runner"] == 0 and g["peak"] == 3.0


def test_last_candle_alone_is_not_held():
    # the final candle in the window has no second candle: unconfirmed, and the 24 h price can't sneak it back in
    c1m = flat(range(0, 601, 60)) + [[1200, 1.0, 12.0, 1.0, 11.0]]
    g = grade(2, 0, c1m, [])
    assert g["runner"] == 0 and g["peak"] == 1.0 and g["p24"] == 1.0


def test_overlapping_candles_are_not_two_in_a_row():
    # the 5-minute candle that covers the last 1-minute candles is the same trading, not a second candle
    c1m = flat(range(0, 57481, 60))
    c1m[-1] = [57480, 1.0, 12.0, 1.0, 11.0]           # the 1-minute data ends at 57540 with one spike
    c5m = flat(range(0, 86401, 300))
    c5m[191] = [57300, 1.0, 12.0, 1.0, 11.0]          # the same spike inside the 5-minute candle 57300-57600
    assert grade(2, 0, c1m, c5m)["runner"] == 0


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
    c5m[-2] = [69900, 1.0, 11.0, 1.0, 10.5]
    c5m[-1] = [70200, 10.5, 11.5, 10.0, 11.0]
    g = grade(2, 0, c1m, c5m)
    assert g["runner"] == 1 and g["coarse"] == 0


def test_beyond_24h_ignored():
    c1m = flat(range(0, 57541, 60))
    c5m = flat(range(0, 90001, 300))
    c5m[-2] = [89700, 1.0, 11.0, 1.0, 10.5]
    c5m[-1] = [90000, 10.5, 11.5, 10.0, 11.0]
    assert grade(2, 0, c1m, c5m)["runner"] == 0


def test_coarse_when_no_1m():
    c5m = [[0, 1.0, 1.0, 1.0, 2.0], [300, 2.0, 30.0, 2.0, 25.0], [600, 25.0, 30.0, 24.0, 26.0]]
    g = grade(2, 0, [], c5m)
    assert g["coarse"] == 1 and g["entry"] == 2.0 and g["runner"] == 1


def test_price_lists_disagree():
    # seen 20 Oct (69 of ~10,000 coins): pump.fun's 5-minute candles sat 50-400x away from its 1-minute candles for
    # the very same minutes, so the 5-minute tail (hours 15-24) can't be trusted either
    c1m = flat(range(0, 3601, 60))
    c5m = flat(range(0, 86401, 300))
    assert not price_lists_disagree(c1m, c5m)
    assert not price_lists_disagree([], c5m)                  # nothing to compare with
    away = [list(c) for c in c5m]
    away[2] = [600, 86.0, 86.0, 86.0, 86.0]
    assert price_lists_disagree(c1m, away)
    late = [list(c) for c in c5m]
    late[100] = [30000, 86.0, 86.0, 86.0, 86.0]                # after the 1-minute data ends: nothing to compare
    assert not price_lists_disagree(c1m, late)
    close = [list(c) for c in c5m]
    close[2] = [600, 1.0, 1.8, 1.0, 1.0]                       # within 2x: the same trades
    assert not price_lists_disagree(c1m, close)


def test_parse_candles():
    rows = [{"timestamp": 120000, "open": "1", "high": "3", "low": "0.5", "close": "2", "volume": "9"},
            {"timestamp": 60000, "open": "1", "high": "1", "low": "1", "close": "1", "volume": "1"}]
    assert parse_candles(rows) == [(60.0, 1.0, 1.0, 1.0, 1.0), (120.0, 1.0, 3.0, 0.5, 2.0)]


def test_parse_candles_with_empty_values():
    # seen live 16 Oct: pump.fun sends some candles with high/low = null (open == close); 51 coins' grading crashed
    rows = [{"timestamp": 60000, "open": "2", "high": None, "low": None, "close": "3", "volume": "0.19"},
            {"timestamp": 120000, "open": None, "high": "5", "low": "1", "close": "4", "volume": "1"},
            {"timestamp": 180000, "open": "4", "high": "nan", "low": "", "close": "4", "volume": "1"},
            {"timestamp": None, "open": "1", "high": "1", "low": "1", "close": "1", "volume": "1"}]
    # high/low rebuilt from open and close (never a higher price than was really traded); a candle without an
    # open or close, or without a time, is left out
    assert parse_candles(rows) == [(60.0, 2.0, 3.0, 2.0, 3.0), (180.0, 4.0, 4.0, 4.0, 4.0)]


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



def test_window_is_24h_after_alert():
    # owner's rule: 10x within 24 h after the ALERT (not after launch)
    c1m = flat(range(0, 3661, 60))
    c5m = flat(range(0, 89701, 300))
    c5m[-2] = [89400, 1.0, 11.0, 1.0, 10.5]
    c5m[-1] = [89700, 10.5, 11.0, 10.2, 10.6]        # 24 h 55 min after launch = 23 h 55 min after a 60-min alert
    assert grade(60, 0, c1m, c5m)["runner"] == 1
    assert grade(2, 0, c1m, c5m)["runner"] == 0      # for a 2-min alert that's past 24 h


class FailHttp:
    def __init__(self): self.calls = 0
    def get_json(self, url, params=None, timeout=20):
        self.calls += 1
        return 0, None


def mk_at(now, **coin):
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    s = Store(pathlib.Path(d.name), clock=lambda: now, **({"disk_free_gb": coin.pop("disk")} if "disk" in coin else {}))
    s.add_coin({"mint": "m", "created": 0.0, **coin})
    s.schedule("m", "grade5m", 25.5 * 60, 25.5 * 3600)
    s.take_due("grade5m", now, 10)
    return d, s


def test_grade5m_failure_retries_later():
    now = 25.6 * 3600
    d, s = mk_at(now, trades_saved=1)
    s.put_candles1m("m", flat(range(0, 3601, 60)))
    grade5m_job(s, FailHttp(), "m")
    state, due = s.db.execute("SELECT state, due FROM checkpoints").fetchone()
    assert state == 0 and abs(due - (now + 1200)) < 1
    assert s.get_candles1m("m") is not None and s.coin("m")["graded"] == 0
    s.close()


def test_grade5m_gives_up_after_80h():
    d, s = mk_at(81 * 3600.0, trades_saved=1)
    s.put_candles1m("m", flat(range(0, 3601, 60)))
    grade5m_job(s, FailHttp(), "m")
    assert s.db.execute("SELECT state FROM checkpoints").fetchone()[0] == 4
    assert s.get_candles1m("m") is None
    s.close()


def test_grade5m_truncated_marks_incomplete():
    d, s = mk_at(90 * 3600.0, trades_saved=1)       # no 1m cache, and 5m candles no longer reach launch
    grade5m_job(s, CandleHttp(range(4 * 3600, 4 * 3600 + 1000 * 300, 300)), "m")
    assert s.coin("m")["graded"] == 2               # 2 = incomplete history: unknown, NOT "not a runner"
    assert s.db.execute("SELECT COUNT(*) FROM grades").fetchone()[0] == 0
    s.close()


def test_grade5m_price_lists_disagree_marks_incomplete():
    d, s = mk_at(25.6 * 3600, trades_saved=1)
    s.put_candles1m("m", flat(range(0, 3601, 60)))
    rows = [[t, 86.0, 86.0, 86.0, 86.0] for t in range(0, 86401, 300)]   # a whole other price level

    class Http:
        def get_json(self, url, params=None, timeout=20):
            return 200, [{"timestamp": r[0] * 1000, "open": r[1], "high": r[2], "low": r[3], "close": r[4]}
                         for r in rows]
    grade5m_job(s, Http(), "m")
    assert s.coin("m")["graded"] == 2               # unknown, NOT "did not run" and NOT a 86x runner
    assert s.db.execute("SELECT COUNT(*) FROM grades").fetchone()[0] == 0
    assert s.get_candles1m("m") is None
    s.close()


def test_grade5m_low_disk_still_grades():
    d, s = mk_at(25.6 * 3600, trades_saved=1, disk=lambda: 1.0)
    s.put_candles1m("m", flat(range(0, 3601, 60)))
    grade5m_job(s, CandleHttp(range(0, 86401, 300)), "m")
    assert s.db.execute("SELECT COUNT(*) FROM grades").fetchone()[0] == 6
    s.flush()
    assert not list((pathlib.Path(d.name) / "candles").glob("*.gz"))   # raw candles skipped when disk is low
    s.close()


if __name__ == "__main__": run(globals())
