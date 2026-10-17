import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import tempfile
from tests._t import run
from tracker.alert_grader import GIVE_UP_S, GRADE_AFTER_S, AlertGrader, candles_of, grade_alert
from tracker.alerts import AlertBook
from tracker.config import HORIZON_H
from tracker.grader import grade
from tracker.store import Store

T = 1792200000.0                                         # launch


def five_min(start, prices, step=300):
    return [(start + i * step, p, p, p, p) for i, p in enumerate(prices)]


def setup(candidate=True, with_candles=True, peak=12.0):
    d = pathlib.Path(tempfile.mkdtemp())
    store = Store(d, clock=lambda: T)
    coin = {"mint": "COIN1", "created": T, "creator": "C", "name": "n", "symbol": "S"}
    if candidate:
        coin["trades_saved"] = 5
    store.add_coin(coin)
    if with_candles:
        c5 = five_min(T, [1.0] * 2 + [peak] + [2.0] * 300)
        store.append("candles", {"mint": "COIN1", "interval": "5m", "fetched": T + 25.5 * 3600, "candles": c5},
                     T + 25.5 * 3600)
        store.flush()
    book = AlertBook(d / "alerts.db")
    book.add({"mint": "COIN1", "try_id": "H10a@T2", "freeze_id": "F1", "moment_min": 2, "created": T,
              "due_ts": T + 120, "alert_ts": T + 125, "score": 0, "threshold": 0, "reasons": ["x"]})
    return d, store, book


def test_graded_from_the_real_alert_time():
    d, store, book = setup()
    g = AlertGrader(book, store, d, log=lambda m: None)
    assert g.grade_due(T + GRADE_AFTER_S - 1) == 0               # too early
    assert g.grade_due(T + GRADE_AFTER_S + 1) == 1
    a = book.recent()[0]
    c1m, c5m = candles_of(d, "COIN1", {"2026-10-17", "2026-10-18", "2026-10-19"})
    want = grade((a["alert_ts"] - a["created"]) / 60, T, [], c5m[0][1])
    assert a["runner"] == want["runner"] == 1 and a["entry_sol"] == want["entry"] and a["coarse"] == 1
    assert abs(a["peak_x"] - want["peak"] / want["entry"]) < 1e-12 and a["graded_ts"] == T + GRADE_AFTER_S + 1


def test_a_candidate_waits_for_the_tracker_then_gives_up():
    d, store, book = setup(with_candles=False)
    calls = []

    class Http:
        def get_json(self, *a, **k):
            calls.append(1)
            return 500, None
    g = AlertGrader(book, store, d, http=Http(), log=lambda m: None)
    assert g.grade_due(T + GRADE_AFTER_S + 1) == 0 and calls == []   # the tracker's own grader will fetch it
    assert g.grade_due(T + 81 * 3600) == 0 and len(calls) == 1   # the grader gave up: one fetch of its own (failed)
    assert g.grade_due(T + GIVE_UP_S) == 1
    assert book.recent()[0]["grade_note"] == "no price data" and book.recent()[0]["runner"] is None


def test_a_non_candidate_gets_its_own_fetch():
    d, store, book = setup(candidate=False, with_candles=False)
    c5 = five_min(T, [1.0] * 3 + [1.5] * 300)

    class Http:
        def get_json(self, url, params=None, **k):
            assert params["interval"] == "5m"
            return 200, [{"timestamp": int(c[0] * 1000), "open": c[1], "high": c[2], "low": c[3], "close": c[4]}
                         for c in c5]
    g = AlertGrader(book, store, d, http=Http(), log=lambda m: None)
    assert g.grade_due(T + GRADE_AFTER_S + 1) == 1
    a = book.recent()[0]
    assert a["runner"] == 0 and a["coarse"] == 1 and abs(a["p24_x"] - 1.5) < 1e-9
    store.flush()
    assert candles_of(d, "COIN1", {"2026-10-17"})[1]                     # saved like the grader's (store clock = T)


def test_grade_alert_needs_candles_past_the_horizon():
    a = {"alert_ts": T + 125, "created": T}
    early = [(T + 3600, five_min(T, [1.0] * 10))]
    assert grade_alert(a, None, early) is None
    late = [(T + 125 + HORIZON_H * 3600, five_min(T, [1.0] * 300))]
    assert grade_alert(a, None, late)["runner"] == 0


if __name__ == "__main__": run(globals())
