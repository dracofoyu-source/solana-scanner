import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import tempfile
from tests._t import run
from tracker.alert_grader import (GIVE_UP_S, GRADE_AFTER_S, MAX_OWN_TRIES, AlertGrader, candles_of, days_between,
                                  grade_alert)
from tracker.alerts import AlertBook
from tracker.config import GRADE5M_AGE_H, HORIZON_H, LAUNCH_PRICE
from tracker.grader import grade
from tracker.live_context import _day
from tracker.store import Store

T = 1792200000.0                                         # launch


def five_min(start, prices, step=300):
    return [(start + i * step, p, p, p, p) for i, p in enumerate(prices)]


def pump_page(candles, params):
    """pump.fun's website candles API answering `params` over these candles (newest `count` up to `to`, oldest first)."""
    upto = [c for c in candles if c[0] * 1000 <= params["to"]]
    page = upto[-params["count"]:]
    return 200, {"candles": [{"openTimeMs": int(c[0] * 1000), "open": str(c[1]), "high": str(c[2]), "low": str(c[3]),
                              "close": str(c[4]), "final": True} for c in page],
                 "hasOlder": len(upto) > len(page), "source": "indexed"}


def add(store, book, mint, candidate=True, ck_state=0, try_id="H10a@T2", alert_age=125):
    """A coin as the feed adds it (its 25.5 h grading checkpoint scheduled; ck_state 3 = the tracker's job found it
    not a candidate, None = no checkpoint row) and one alert on it."""
    coin = {"mint": mint, "created": T, "creator": "C", "name": "n", "symbol": "S"}
    if candidate:
        coin["trades_saved"] = 5
    store.add_coin(coin)
    if ck_state is not None:
        store.schedule(mint, "grade5m", GRADE5M_AGE_H * 60, T + GRADE5M_AGE_H * 3600)
        if ck_state:
            store.finish(mint, "grade5m", GRADE5M_AGE_H * 60, ck_state)
    book.add({"mint": mint, "try_id": try_id, "freeze_id": "F1", "moment_min": 2, "created": T,
              "due_ts": T + 120, "alert_ts": T + alert_age, "score": 0, "threshold": 0, "reasons": ["x"]})


def setup(candidate=True, with_candles=True, peak=12.0, ck_state=0):
    d = pathlib.Path(tempfile.mkdtemp())
    store = Store(d, clock=lambda: T)
    book = AlertBook(d / "alerts.db")
    add(store, book, "COIN1", candidate, ck_state)
    if with_candles:
        c5 = five_min(T, [1.0] * 2 + [peak] * 2 + [2.0] * 300)      # held for two candles (owner, 20 Oct)
        store.append("candles", {"mint": "COIN1", "interval": "5m", "fetched": T + 25.5 * 3600, "candles": c5},
                     T + 25.5 * 3600)
        store.flush()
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


def test_a_candidate_waits_for_the_tracker_then_gets_three_tries():
    d, store, book = setup(with_candles=False)
    calls = []

    class Http:
        def get_json(self, *a, **k):
            calls.append(1)
            return 500, None
    g = AlertGrader(book, store, d, http=Http(), log=lambda m: None)
    assert g.grade_due(T + GRADE_AFTER_S + 1) == 0 and calls == []   # the tracker's own job is still due: it fetches
    assert g.grade_due(T + 81 * 3600) == 0 and len(calls) == 1   # the tracker gave up: a fetch of our own (failed)
    assert g.grade_due(T + GIVE_UP_S) == 0 and len(calls) == 2   # past the give-up time, but only 2 tries so far
    assert g.grade_due(T + GIVE_UP_S + 600) == 1 and len(calls) == MAX_OWN_TRIES
    assert book.recent()[0]["grade_note"] == "no price data" and book.recent()[0]["runner"] is None


def test_429s_take_the_same_path_as_any_failed_fetch():
    """30 Oct: grader._fetch learned to report why it failed (an optional list) and the tracker's own 24 h job now
    retries 429s past 80 h; the alert grader calls _fetch without it and keeps today's rule: its own tries, then
    "no price data" once past GIVE_UP_S with MAX_OWN_TRIES spent."""
    d, store, book = setup(with_candles=False)
    calls = []

    class Http:
        def get_json(self, *a, **k):
            calls.append(1)
            return 429, None                                     # Http's answer after its own 3 tries
    g = AlertGrader(book, store, d, http=Http(), log=lambda m: None)
    assert g.grade_due(T + GRADE_AFTER_S + 1) == 0 and calls == []
    assert g.grade_due(T + 81 * 3600) == 0 and len(calls) == 1
    assert g.grade_due(T + GIVE_UP_S) == 0 and len(calls) == 2
    assert g.grade_due(T + GIVE_UP_S + 600) == 1 and len(calls) == MAX_OWN_TRIES
    assert book.recent()[0]["grade_note"] == "no price data" and book.recent()[0]["runner"] is None


def test_a_coin_the_tracker_skipped_gets_its_own_fetch():
    for ck_state in (3, None):                                   # skipped as not a candidate / no checkpoint row
        d, store, book = setup(candidate=False, with_candles=False, ck_state=ck_state)
        c5 = five_min(T, [1.0] * 3 + [1.5] * 300)

        class Http:
            def get_json(self, url, params=None, **k):
                assert params["res"] == "5m"
                return pump_page(c5, params)
        g = AlertGrader(book, store, d, http=Http(), log=lambda m: None)
        assert g.grade_due(T + GRADE_AFTER_S + 1) == 1
        a = book.recent()[0]
        assert a["runner"] == 0 and a["coarse"] == 1 and abs(a["p24_x"] - 1.5) < 1e-9
        store.flush()
        assert candles_of(d, "COIN1", {"2026-10-17"})[1]                 # saved like the grader's (store clock = T)


def test_a_coin_that_became_a_candidate_late_is_fetched_by_us():
    # skipped at 25.5 h (not a candidate then), graduated later: the tracker won't fetch again, so we do
    d, store, book = setup(candidate=False, with_candles=False, ck_state=3)
    store.update_coin("COIN1", migrated=T + 30 * 3600)
    calls = []

    class Http:
        def get_json(self, url, params=None, **k):
            calls.append(1)
            return pump_page(five_min(T, [1.0] * 300), params)
    g = AlertGrader(book, store, d, http=Http(), log=lambda m: None)
    assert g.grade_due(T + 31 * 3600) == 1 and calls == [1]


def test_one_bad_coin_never_stops_the_others():
    d = pathlib.Path(tempfile.mkdtemp())
    store = Store(d, clock=lambda: T)
    book = AlertBook(d / "alerts.db")
    add(store, book, "BAD", candidate=False, ck_state=3)
    add(store, book, "GOOD", candidate=False, ck_state=3)
    logs = []

    class Http:
        def get_json(self, url, params=None, **k):
            if "BAD" in url:                                     # not bar objects: a failed try, never a crash
                return 200, {"candles": [[1, 2, 3]], "hasOlder": False, "source": "indexed"}
            return pump_page(five_min(T, [1.0] * 300), params)
    g = AlertGrader(book, store, d, http=Http(), log=logs.append)
    assert g.grade_due(T + GRADE_AFTER_S + 1) == 1               # GOOD graded although BAD (first) failed
    by = {a["mint"]: a for a in book.recent()}
    assert by["GOOD"]["runner"] == 0 and by["BAD"]["graded_ts"] is None and g.tries["BAD"] == 1
    for i in range(MAX_OWN_TRIES):                               # past the give-up time and 3 failed tries: given up
        g.grade_due(T + GIVE_UP_S + 600 * i)
    assert {a["mint"]: a for a in book.recent()}["BAD"]["grade_note"] == "no price data"


def test_history_incomplete():
    d, store, book = setup(with_candles=False)
    late = five_min(T + 2 * 3600, [1.0] * 1000)                  # 1,000 candles that no longer reach the launch
    store.append("candles", {"mint": "COIN1", "interval": "5m", "fetched": T + 25.5 * 3600, "candles": late},
                 T + 25.5 * 3600)
    store.flush()
    g = AlertGrader(book, store, d, log=lambda m: None)
    assert g.grade_due(T + GRADE_AFTER_S + 1) == 1
    a = book.recent()[0]
    assert a["grade_note"] == "history incomplete" and a["runner"] is None


def test_price_lists_disagree_is_history_incomplete():
    d, store, book = setup(with_candles=False)
    c1 = [(T + 60 * i, 1.0, 1.0, 1.0, 1.0) for i in range(900)]
    store.append("candles", {"mint": "COIN1", "interval": "1m", "fetched": T + 15 * 3600, "candles": c1},
                 T + 15 * 3600)
    other = five_min(T, [86.0] * 300)                            # the same minutes at a whole other price level
    store.append("candles", {"mint": "COIN1", "interval": "5m", "fetched": T + 25.5 * 3600, "candles": other},
                 T + 25.5 * 3600)
    store.flush()
    g = AlertGrader(book, store, d, log=lambda m: None)
    assert g.grade_due(T + GRADE_AFTER_S + 1) == 1
    a = book.recent()[0]
    assert a["grade_note"] == "history incomplete" and a["runner"] is None


def test_several_alerts_on_one_coin_each_from_its_own_time_with_fine_candles():
    d, store, book = setup(peak=2.0)                             # 5-minute candles that agree with the 1-minute ones
    add(store, book, "COIN1", try_id="H5b@T5", alert_age=420)    # the same coin, a second idea, 7 min old
    c1 = [(T + 60 * i, p, p, p, p) for i, p in enumerate([1.0] * 5 + [1.1] * 5 + [2.0] * 890)]
    store.append("candles", {"mint": "COIN1", "interval": "1m", "fetched": T + 15 * 3600, "candles": c1},
                 T + 15 * 3600)
    store.flush()
    g = AlertGrader(book, store, d, log=lambda m: None)
    assert g.grade_due(T + GRADE_AFTER_S + 1) == 2
    c1m, c5m = candles_of(d, "COIN1", days_between(T, T + GRADE_AFTER_S + 1))
    for a in book.recent():
        want = grade((a["alert_ts"] - T) / 60, T, c1m, c5m[0][1])
        assert a["coarse"] == 0 and a["entry_sol"] == want["entry"] and a["runner"] == want["runner"], a["try_id"]
    entries = {a["try_id"]: a["entry_sol"] for a in book.recent()}
    assert entries["H10a@T2"] == 1.0 and entries["H5b@T5"] == 1.1         # bought at its own time


def test_days_between():
    late = 1792195200.0 + 23.5 * 3600                            # 23:30 UTC
    days = days_between(late, late + 4 * 86400)
    assert len(days) == 5 and _day(late) in days and _day(late + 4 * 86400) in days
    assert len(days_between(late, late + 30 * 86400)) == 6       # capped


def test_grade_alert_needs_candles_past_the_horizon():
    a = {"alert_ts": T + 125, "created": T}
    early = [(T + 3600, five_min(T, [1.0] * 10))]
    assert grade_alert(a, None, early) is None
    late = [(T + 125 + HORIZON_H * 3600, five_min(T, [1.0] * 300))]
    assert grade_alert(a, None, late)["runner"] == 0


def test_non_standard_curve_is_never_a_runner():
    # seen 15-20 Oct: ~17% of coins close far below a standard curve's launch price; their "10x" is no run
    a = {"alert_ts": T + 125, "created": T}
    five = five_min(T, [x * LAUNCH_PRICE for x in [0.02, 0.02, 0.4, 0.4] + [0.3] * 300])
    g = grade_alert(a, None, [(T + 26 * 3600, five)])
    assert g["runner"] == 0 and g["mins_to_10x"] is None and g["p24_x"] <= 1.0 and g["grade_note"] == "non-standard curve"
    assert grade((a["alert_ts"] - T) / 60, T, [], five)["runner"] == 1     # the runner rule alone would count it
    std = five_min(T, [x * LAUNCH_PRICE for x in [1.0, 1.0, 12.0, 12.0] + [2.0] * 300])
    g = grade_alert(a, None, [(T + 26 * 3600, std)])
    assert g["runner"] == 1 and g["grade_note"] is None
    pool = [(T + 26 * 3600, five_min(T, [x * LAUNCH_PRICE for x in [1.0, 1.0, 11.0, 11.0] + [0.7] * 300]))]
    assert grade_alert(a, None, pool, migrated=T + 700)["grade_note"] is None   # in its pool, above the floor
    assert grade_alert(a, None, pool)["grade_note"] == "non-standard curve"     # no migration time: below launch


def test_the_coins_migration_time_reaches_the_check():
    d, store, book = setup(with_candles=False)
    store.update_coin("COIN1", migrated=T + 700)
    five = five_min(T, [x * LAUNCH_PRICE for x in [1.0, 1.0, 11.0, 11.0] + [0.7] * 300])
    store.append("candles", {"mint": "COIN1", "interval": "5m", "fetched": T + 25.5 * 3600, "candles": five},
                 T + 25.5 * 3600)
    store.flush()
    assert AlertGrader(book, store, d, log=lambda m: None).grade_due(T + GRADE_AFTER_S + 1) == 1
    a = book.recent()[0]
    assert a["grade_note"] is None and a["runner"] == 1


def test_untrusted_5m_list_cant_flag_but_the_1m_list_can():
    a = {"alert_ts": T + 125, "created": T}
    late = [(T + 26 * 3600, five_min(T, [0.01 * LAUNCH_PRICE] * 300))]
    fine = [(T + 60 * i, 2 * LAUNCH_PRICE, 2 * LAUNCH_PRICE, 2 * LAUNCH_PRICE, 2 * LAUNCH_PRICE) for i in range(900)]
    assert grade_alert(a, fine, late)["grade_note"] == "history incomplete"
    low = [(T + 60 * i, *[0.02 * LAUNCH_PRICE] * 4) for i in range(900)]
    assert grade_alert(a, low, [(T + 26 * 3600, five_min(T, [2 * LAUNCH_PRICE] * 300))])["grade_note"] ==         "non-standard curve"


if __name__ == "__main__": run(globals())
