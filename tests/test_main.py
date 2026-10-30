import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import gzip
import json
import socket
import tempfile
import time
import urllib.request
from tests._t import run
from tracker.feed import schedule_coin
from tracker.http import Http
from tracker.main import Tracker

def no_practice(why):                     # no practice version is making practice picks, and why not
    return {"version": None, "why_off": why}


OFF = no_practice("the live part is off")


class NoHttp:
    def __init__(self): self.calls = 0
    def get_json(self, url, params=None, timeout=20):
        self.calls += 1
        return 0, None


def mk(now, **kw):
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    kw.setdefault("api_port", 0)
    t = Tracker(data_dir=pathlib.Path(d.name), clock=lambda: now, http=NoHttp(), start_threads=False, **kw)
    return d, t


def drain(t):
    n = 0
    for q in (t.trade_queue, t.queue):
        while (job := q.get(0)) is not None:
            job.fn(); n += 1
    return n


def live_tracker(now):
    from tracker.live_tries import LiveTries
    d, t = mk(now, live=True)
    t.live.load_tries = lambda lab_dir, trade_feed: LiveTries("none", "Nothing has passed the bar yet", None)
    t.live.start(background=False)
    return d, t


def test_live_part_runs_in_the_main_loop():
    now = 1792030000.0
    d, t = live_tracker(now)
    assert t.tick(now) is False and t.live.state == "on"
    assert "live=on (none: 0 live" in t.status_line()
    assert t.live_status() == {"on": True, "text": t.live.status_text(now), "ideas": 0,   # for /api/status (Radar)
                               "practice": no_practice("no practice version yet")}   # none in this test
    t.store.add_coin({"mint": "m1", "created": now})                     # heard by the live part
    t.tick(now + 2)
    assert "m1" in t.live.lc.young
    t.live.stop()
    t.store.close()


def test_a_broken_live_part_never_stops_the_tracker():
    now = 1792030000.0
    d, t = live_tracker(now)
    t.tick(now)

    def boom(_):
        raise ValueError("bad row")
    t.live.lc.due = boom
    assert t.tick(now + 2) is False                                       # the tracker carries on
    assert t.live.state.startswith("off: ValueError") and "live=off: ValueError" in t.status_line()
    assert t.live_status()["on"] is False and t.live_status()["text"].startswith("off: ValueError")
    assert t.live_status()["ideas"] == 0                                 # off: nothing can alert
    t.store.add_coin({"mint": "m2", "created": now + 3})
    assert t.store.coin("m2") is not None and t.tick(now + 4) is False
    t.live.stop()
    t.store.close()


def test_live_status_counts_only_ideas_that_can_alert():
    from tracker.live_tries import LiveTries
    now = 1792030000.0
    d, t = mk(now, live=True)
    assert t.live_status() == {"on": False, "text": "not started", "ideas": 0,
                               "practice": no_practice("the live part is not started")}   # built, not started
    t.live.state, t.live.tries = "on", None                                         # starting: ideas not read yet
    assert t.live_status()["ideas"] == 0
    t.live.tries = LiveTries("live", "2 ideas live", "F1", tries=["a", "b"], not_live=["c"])
    assert t.live_status() == {"on": True, "text": t.live.status_text(now), "ideas": 2,
                               "practice": no_practice("not started")}             # practice.db opens at start
    t.live.tries = LiveTries("not_live", "none can run on time", "F1", not_live=["c"])
    assert t.live_status()["ideas"] == 0
    t.live.tries = LiveTries("refused", "No alerts: the freeze changed", "F1", tries=["a"])
    assert t.live_status()["ideas"] == 0                                            # refused: nothing fires
    t.live.tries = LiveTries("live", "1 idea live", "F1", tries=["a"])
    t.live.state = "off: ValueError: bad row"                                       # switched off: nothing fires
    assert t.live_status()["ideas"] == 0
    t.live = None
    t.live_off = "start failed (OSError: x)"
    assert t.live_status() == {"on": False, "text": "off: start failed (OSError: x)", "ideas": 0,
                               "practice": no_practice("the live part is off: start failed (OSError: x)")}
    d2, t2 = mk(now)                                                                # the live part not asked for
    assert t2.live_status() == {"on": False, "text": "off", "ideas": 0, "practice": OFF}
    t.store.close()
    t2.store.close()


def test_a_broken_alert_file_never_stops_the_tracker():
    now = 1792030000.0
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    (pathlib.Path(d.name) / "alerts.db").write_bytes(b"this is not a database " * 200)
    t = Tracker(data_dir=pathlib.Path(d.name), clock=lambda: now, http=NoHttp(), start_threads=False, api_port=0,
                live=True)                                          # building it never opens the file
    t.start_live()
    assert t.live.state.startswith("off: start failed") and t.store.listeners == []
    assert t.tick(now) is False and "live=off: start failed" in t.status_line()
    t.store.close()


def test_a_start_or_tick_that_raises_drops_only_the_live_part():
    now = 1792030000.0
    d, t = mk(now, live=True)

    def boom(*a, **k):
        raise OSError("disk says no")
    t.live.start = boom
    t.start_live()
    assert t.live is None and "live=off: start failed (OSError" in t.status_line()
    assert t.tick(now) is False
    d2, t2 = live_tracker(now)
    t2.live.tick = boom
    assert t2.tick(now) is False and t2.live is None and "live=off: OSError" in t2.status_line()
    t.store.close()
    t2.store.close()


def test_a_dropped_live_part_still_writes_its_counters():
    from tracker.alerts import AlertBook
    now = 1792030000.0
    d, t = live_tracker(now)
    t.tick(now)
    t.live.counts[("H10a@T2", "scored")] += 4

    def boom(_):
        raise RuntimeError("x")
    t.live.tick = boom
    t.tick(now + 2)
    assert t.live is None
    got = AlertBook(pathlib.Path(d.name) / "alerts.db").counts()
    assert got == {(AlertBook.day(now), "H10a@T2", "scored"): 4}, got     # dated by the tracker's clock, not the PC's
    t.store.close()


def test_stop_file_with_the_live_part():
    now = 1792030000.0
    d, t = live_tracker(now)
    t.tick(now)
    (pathlib.Path(d.name) / "STOP").write_text("")
    assert t.tick(now + 2) is True and t.store.listeners == []


def test_restart_requeues_and_records_gap():
    now = 10000.0
    d, t = mk(now)
    t.store.schedule("m", "dex", 1, 5.0); t.store.take_due("dex", now, 10)        # left "queued" by a crash
    t.store.meta_set("heartbeat", now - 600)
    t.on_start(now)
    assert t.store.peek_due("dex", now) == (1, 5.0)
    gaps = t.store.db.execute("SELECT start, end, reason FROM gaps").fetchall()
    assert [tuple(g) for g in gaps] == [(now - 600, now, "down")]
    t.store.close()


def test_sleep_backlog_drops_expired_trade_jobs():
    now = 100000.0
    d, t = mk(now)
    for i in range(100):
        c = {"mint": f"c{i}", "created": now - 15.5 * 3600, "last_m5": 40}   # busy: both downloads are due
        t.store.add_coin(c); schedule_coin(t.store, c)
    added, passes = 0, 0
    while (n := t.schedule_pump(now)):       # at most 200 per kind per pass (one pass every 2 s live)
        added += n; passes += 1
    assert added == 100 * 2 and passes == 1          # 2 trade checkpoints each; non-candidate grade1m settled directly
    ran = drain(t)
    assert ran == 0 and t.trade_queue.dropped["trades"] == 200
    st = dict(t.store.db.execute("SELECT kind, GROUP_CONCAT(DISTINCT state) FROM checkpoints "
                                 "WHERE kind IN ('trades','grade1m') GROUP BY kind").fetchall())
    assert st == {"trades": "4", "grade1m": "3"}  # grade1m settled without a download (non-candidates = 3)
    assert t.http.calls == 0
    t.store.close()


def test_stop_file_flushes():
    now = 1792030000.0
    d, t = mk(now)
    t.store.append("events", {"x": 1})
    (pathlib.Path(d.name) / "tracker.pid").write_text("123")
    (pathlib.Path(d.name) / "STOP").write_text("")
    assert t.check_stop() is True
    assert not (pathlib.Path(d.name) / "STOP").exists()
    assert not (pathlib.Path(d.name) / "tracker.pid").exists()     # a stale pid can't point at another program
    f = next((pathlib.Path(d.name) / "events").glob("*.jsonl.gz"))
    assert gzip.open(f, "rt").read().strip() == '{"x":1}'


def test_no_stop_file():
    d, t = mk(1000.0)
    assert t.check_stop() is False
    t.store.close()


def test_status_line_low_disk():
    d, t = mk(1000.0, disk_free_gb=lambda: 4.0)
    assert "LOW DISK" in t.status_line()
    t.store.close()
    d2, t2 = mk(1000.0, disk_free_gb=lambda: 50.0)
    assert "LOW DISK" not in t2.status_line()
    t2.store.close()


def test_the_running_list_has_its_own_dexscreener_allowance():
    d, t = mk(1000.0)
    b = t.buckets["api.dexscreener.com"]
    b.wait(); b.wait()                                        # the snapshotter used the whole shared burst...
    assert b.try_take() is True and b.try_take() is True      # ...and the list's 2 calls are still there
    assert "running={'ok': 0, 'failed': 0}" in t.status_line()
    t.store.close()


def test_audit_starts_clock_then_runs_weekly():
    now = 1000000.0
    d, t = mk(now)
    t.schedule_pump(now)
    assert float(t.store.meta_get("last_audit")) == now      # first start: just starts the 7-day clock
    t.store.add_coin({"mint": "old", "created": now + 7 * 86400 - 30 * 3600})
    assert t.schedule_pump(now + 7 * 86400) == 1             # one audit job for the one eligible coin
    t.store.close()



def test_trades_younger_age_first_then_newest():
    now = 10000.0
    d, t = mk(now)
    for mint, age, due in (("A", 30, 100.0), ("B", 2, 50.0), ("C", 2, 90.0), ("D", 5, 95.0)):
        t.store.add_coin({"mint": mint, "created": 0.0, "last_m5": 40})
        t.store.schedule(mint, "trades", age, due, deadline=now + 600)
    t.schedule_pump(now)
    order = []
    while (job := t.trade_queue.get(0)) is not None:
        order.append(job.fn.args[2])
    assert order == ["C", "B", "D", "A"]
    t.store.close()



def test_grades_not_starved_by_trades():
    now = 200000.0
    d, t = mk(now)
    t.store.add_coin({"mint": "g", "created": now - 26 * 3600, "trades_saved": 3})
    t.store.schedule("g", "grade5m", 25.5 * 60, now - 1800)
    for i in range(50):
        t.store.add_coin({"mint": f"t{i}", "created": now - 120, "last_m5": 40})   # busy: a download is due
        t.store.schedule(f"t{i}", "trades", 2, now - 10, deadline=now + 300)
    t.schedule_pump(now)
    # 30 Oct: trade downloads have their own queue and worker (pump.fun's trade list has its own budget), so a grade
    # never waits behind them -- and they never wait behind the grades' slow candle calls
    assert t.queue.qsize() == 1 and t.trade_queue.qsize() == 50
    assert t.queue.get(0).kind == "grade5m"
    assert {t.trade_queue.get(0).kind for _ in range(50)} == {"trades"}
    t.store.close()


def test_overdue_grades_wait_behind_live_trade_downloads():
    """29 Oct: after an outage ~1,800 24 h grades are overdue at once; they must not starve the live 10-minute trade
    downloads (whose deadlines would expire into new holes). A grade on time still goes first."""
    now = 400000.0
    d, t = mk(now)
    t.store.add_coin({"mint": "late", "created": now - 40 * 3600, "trades_saved": 3})     # 14.5 h overdue
    t.store.schedule("late", "grade5m", 25.5 * 60, now - 14.5 * 3600)
    t.store.add_coin({"mint": "t0", "created": now - 700, "last_m5": 40})
    t.store.schedule("t0", "trades", 10, now - 10, deadline=now + 900)
    t.schedule_pump(now)
    assert t.trade_queue.get(0).kind == "trades"             # its own queue (30 Oct): it never waits behind a grade
    t.store.add_coin({"mint": "ontime", "created": now - 26 * 3600, "trades_saved": 3})  # 30 min after its due time
    t.store.schedule("ontime", "grade5m", 25.5 * 60, now - 1800)
    t.schedule_pump(now)
    assert [t.queue.get(0).fn.args[2] for _ in range(2)] == ["ontime", "late"]   # an on-time grade goes first
    t.store.close()


def test_pump_budget_covers_the_website_api_host():
    """A host without a bucket has no limit at all (29 Oct switch). 30 Oct: the trade list has a lane of its own; the
    candles keep the host's bucket, paced by their own PUMP_CANDLE_PER_MIN (PUMP_PER_MIN stays live_context's timing
    bound only)."""
    from tracker.config import (PUMP_BURST, PUMP_CANDLE_PER_MIN, PUMP_CANDLES, PUMP_PER_MIN, PUMP_TRADES,
                                PUMP_TRADES_PER_MIN)
    from tracker.main import PUMP_HOST, PUMP_TRADES_LANE
    d, t = mk(1.0)
    h = Http(t.buckets)
    assert PUMP_HOST == "frontend-api-v3.pump.fun" and PUMP_TRADES_LANE == "frontend-api-v3.pump.fun/trades"
    assert h.lane(PUMP_TRADES.format(mint="M")) == PUMP_TRADES_LANE
    assert h.lane(PUMP_CANDLES.format(mint="M")) == PUMP_HOST
    assert h.lane("https://frontend-api-v3.pump.fun/coins/M") == PUMP_HOST          # anything else: the host's
    assert abs(t.buckets[PUMP_HOST].rate * 60 - PUMP_CANDLE_PER_MIN) < 1e-9 and t.buckets[PUMP_HOST].burst == PUMP_BURST
    assert PUMP_CANDLE_PER_MIN < PUMP_PER_MIN                    # 30 Oct: the candles wanted ~7 s apart
    assert t.buckets[PUMP_TRADES_LANE].rate * 60 == PUMP_TRADES_PER_MIN
    t.store.close()


def test_trade_downloads_use_their_own_worker_and_session():
    """30 Oct: a grade waiting on the candles' budget must not hold up a 10-minute trade download."""
    now = 100000.0
    d, t = mk(now)
    t.store.add_coin({"mint": "b", "created": now - 700, "last_m5": 40})
    t.store.schedule("b", "trades", 10, now - 10, deadline=now + 900)
    t.store.add_coin({"mint": "g", "created": now - 26 * 3600, "trades_saved": 3})
    t.store.schedule("g", "grade5m", 25.5 * 60, now - 60)
    t.trade_http = object()                                  # tell the two sessions apart (mk gives both one fake)
    assert t.schedule_pump(now) == 2
    trade, grade = t.trade_queue.get(0), t.queue.get(0)
    assert trade.fn.args[1] is t.trade_http and grade.fn.args[1] is t.http
    assert t.trade_worker.name == "pump-trades" and t.trade_worker.queue is t.trade_queue
    assert "trade_queue=0" in t.status_line()
    t.store.close()


def test_non_candidate_grades_finished_without_queue():
    now = 200000.0
    d, t = mk(now)
    t.store.add_coin({"mint": "q", "created": now - 26 * 3600})
    t.store.schedule("q", "grade5m", 25.5 * 60, now - 1800)
    t.store.schedule("q", "grade1m", 15 * 60, now - 10, deadline=now + 600)
    assert t.schedule_pump(now) == 0 and t.queue.qsize() == 0
    assert {r[0] for r in t.store.db.execute("SELECT state FROM checkpoints")} == {3}
    t.store.close()


def test_status_shows_grade_backlog():
    now = 200000.0
    d, t = mk(now)
    t.store.schedule("x", "grade5m", 25.5 * 60, now - 7200)
    assert "grade_backlog=1 (oldest 120 min)" in t.status_line()
    t.store.close()



def test_restart_removes_stale_stop():
    d, t = mk(5000.0)
    (pathlib.Path(d.name) / "STOP").write_text("")
    t.on_start(5000.0)
    assert not (pathlib.Path(d.name) / "STOP").exists()
    t.store.close()


def test_sleep_jump_records_gap():
    d, t = mk(1000.0)
    assert t.tick(1000.0) is False
    t.tick(1002.0)
    t.tick(1602.0)                                    # the PC slept ~10 minutes: the process was frozen, not restarted
    gaps = [tuple(g) for g in t.store.db.execute("SELECT start, end, reason FROM gaps")]
    assert gaps == [(1002.0, 1602.0, "sleep")]
    t.store.close()


def test_the_x_feed_is_wired_in_and_revived_with_its_memory():
    import requests

    class Offline:                                        # tests never reach GMGN
        headers = {}
        def get(self, *a, **k): raise requests.ConnectionError("offline in tests")
    d, t = mk(1000.0, xfeed_session=Offline())
    assert "x={'polls': 0, 'saved': 0" in t.status_line()
    t.xfeed.seen["already-saved"] = None
    t.xfeed.stats["saved"] = 7
    t.start_thread("xfeed")
    old = t.xfeed
    old.stop.set(); old.join(5)
    t.check_threads()
    assert t.xfeed is not old and t.xfeed.is_alive() and t.revived["xfeed"] == 1
    assert t.xfeed.stats is old.stats and t.xfeed.stats["saved"] == 7 and "already-saved" in t.xfeed.seen
    assert isinstance(t.xfeed.session, Offline)
    t.xfeed.stop.set(); t.xfeed.join(5)
    t.store.close()


def test_the_smart_money_and_telegram_feeds_are_wired_in_and_revived_with_their_memory():
    import requests

    class Offline:                                        # tests never reach GMGN
        def __init__(self): self.headers = {}
        def get(self, *a, **k): raise requests.ConnectionError("offline in tests")
    d, t = mk(1000.0, smart_session=Offline(), tg_session=Offline())
    line = t.status_line()
    assert "smart={'polls': 0, 'saved': 0" in line and "tg={'polls': 0, 'saved': 0" in line
    old = {}
    for name, kind in (("smartfeed", "smartbuys"), ("tgfeed", "tgcalls")):
        feed = old[name] = getattr(t, name)
        assert feed.KIND == kind and feed.name == name
        feed.seen["already-saved"] = None
        feed.stats["saved"] = 7
        t.start_thread(name)
        feed.stop.set(); feed.join(5)
    t.check_threads()
    for name, feed in old.items():
        new = getattr(t, name)
        assert new is not feed and new.is_alive() and t.revived[name] == 1 and type(new) is type(feed)
        assert new.stats is feed.stats and new.stats["saved"] == 7 and "already-saved" in new.seen
        assert new.session is t.gmgn_sessions[name] and isinstance(new.session, Offline)
        new.stop.set(); new.join(5)
    t.store.close()


def test_gmgn_feeds_read_back_what_was_saved_before_a_restart():
    now = time.time()                                    # the feeds read back by the PC's clock, like xfeed
    d, t = mk(now)
    t.store.append("smartbuys", {"mint": "M", "tx": "tx1", "wallet": "W", "side": "buy", "tokens": 2.5}, now)
    t.store.append("tgcalls", {"mint": "M", "channel_id": -1, "msg_id": 5}, now)
    t.store.close()
    t2 = Tracker(data_dir=pathlib.Path(d.name), clock=lambda: now + 60, http=NoHttp(), start_threads=False, api_port=0)
    assert "tx1|W|buy|M|2.5" in t2.smartfeed.seen and "-1:5" in t2.tgfeed.seen
    t2.store.close()


def test_stop_file_stops_the_gmgn_feeds_without_waiting_on_them():
    import requests
    import threading

    class Offline:                                        # tests never reach GMGN
        def __init__(self): self.headers = {}
        def get(self, *a, **k): raise requests.ConnectionError("offline in tests")
    d, t = mk(1000.0, xfeed_session=Offline(), smart_session=Offline(), tg_session=Offline())
    names, joined = ("xfeed", "smartfeed", "tgfeed"), []
    for name in names:
        t.start_thread(name)                              # really running, so a join on them would be reached
        getattr(t, name).join = lambda *a, n=name, **k: joined.append(n)   # a request in flight may take 15 s
    assert all(getattr(t, n).is_alive() for n in names)
    (pathlib.Path(d.name) / "STOP").write_text("")
    assert t.tick(1000.0) is True
    assert joined == [] and all(getattr(t, n).stop.is_set() for n in names)
    for name in names:                                    # told to stop, each one ends on its own
        threading.Thread.join(getattr(t, name), 5)
        assert not getattr(t, name).is_alive()


def test_dead_thread_is_revived():
    d, t = mk(1000.0)
    t.start_thread("worker")
    old = t.worker
    old.stop.set(); old.join(5)
    assert not old.is_alive()
    t.check_threads()
    assert t.worker is not old and t.worker.is_alive() and t.revived["worker"] == 1
    t.worker.stop.set(); t.worker.join(5)
    t.start_thread("trade_worker")
    old = t.trade_worker
    old.stop.set(); old.join(5)
    t.check_threads()
    assert t.trade_worker is not old and t.trade_worker.is_alive() and t.revived["trade_worker"] == 1
    assert t.trade_worker.queue is t.trade_queue and t.trade_worker.done is old.done
    t.trade_worker.stop.set(); t.trade_worker.join(5)
    t.store.close()


def test_a_revived_api_thread_keeps_the_live_status():
    d, t = mk(1000.0)
    t.start_thread("api")
    assert wait_for(lambda: t.api.stats["up"])
    old = t.api
    old.stop.set(); old.join(5)
    assert not old.is_alive()
    t.check_threads()
    new = t.api
    assert new is not old and new.is_alive() and t.revived["api"] == 1
    assert new.live_status == t.live_status and new.running is t.running and new.stats is old.stats
    assert wait_for(lambda: new.stats["up"])
    with urllib.request.urlopen(f"http://127.0.0.1:{new.port}/api/status", timeout=5) as r:
        assert json.loads(r.read())["live"] == {"on": False, "text": "off", "ideas": 0,
                                                "practice": OFF}      # not missing after the revive
    new.stop.set(); new.join(5)
    t.store.close()



def test_on_start_skips_old_schedule_ages():
    d, t = mk(5000.0)
    for a in (2, 5, 10, 15, 30, 60):
        t.store.schedule("m", "trades", a, 100.0 + a)
    t.on_start(5000.0)
    left = [r[0] for r in t.store.db.execute("SELECT age_min FROM checkpoints WHERE state=0 ORDER BY age_min")]
    assert left == [10, 60]
    t.store.close()



def wait_for(cond, secs=5):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_api_thread_serves_status():
    d, t = mk(1000.0)
    t.start_thread("api")
    assert wait_for(lambda: t.api.stats["up"])
    with urllib.request.urlopen(f"http://127.0.0.1:{t.api.port}/api/status", timeout=5) as r:
        st = json.loads(r.read())
        assert r.status == 200 and st["running"] is True
        assert st["live"] == {"on": False, "text": "off", "ideas": 0, "practice": OFF}
    t.api.stop.set(); t.api.join(5)
    assert not t.api.is_alive() and t.api.stats["up"] is False
    t.store.close()


def test_port_taken_tracker_keeps_running():
    blocker = socket.socket()
    blocker.bind(("127.0.0.1", 0)); blocker.listen(1)
    port = blocker.getsockname()[1]
    d, t = mk(1000.0, api_port=port)
    t.start_thread("api")
    assert wait_for(lambda: t.api.stats["bind_failures"] >= 1)
    assert t.api.is_alive() and t.api.stats["up"] is False           # waiting to retry, not crashed
    assert t.tick(1002.0) is False                                    # the tracker carries on
    assert "api=down" in t.status_line()
    t.api.stop.set(); t.api.join(5)
    blocker.close()
    t.store.close()


def test_status_line_shows_api():
    d, t = mk(1000.0)
    assert "api=down" in t.status_line()
    t.store.close()


def test_trade_jobs_needing_no_download_are_settled_when_scheduled():
    """Owner 20 Oct: quiet coins used to wait in the pump.fun queue and expire as "dropped" (~98% of 593 on 20 Oct).
    Now they are settled (3) when scheduled. A 10-minute job whose 10-minute snapshot hasn't landed is still queued
    and decided when it runs, as before."""
    now = 100000.0
    d, t = mk(now)
    coins = {"quiet10": {"m5_at10": 3, "peak_at10": 3, "last_m5": 40},     # quiet at 10 min, busy by 15
             "busy10": {"m5_at10": 40, "peak_at10": 40, "last_m5": 2},     # busy at 10 min, quiet by 15
             "nosnap": {"last_m5": 2},                                       # no 10-minute snapshot yet
             "inst": {"instant": 1, "last_m5": 99, "m5_at10": 99},
             "quiet60": {"m5_at10": 40, "last_m5": 1, "trade_fetches": 1},
             "busy60": {"m5_at10": 2, "last_m5": 50, "trade_fetches": 1}}
    for mint, kw in coins.items():
        t.store.add_coin({"mint": mint, "created": now - 4000, **kw})
        age = 60 if mint.endswith("60") else 10
        t.store.schedule(mint, "trades", age, now - 5, deadline=now + 900)
    t.store.schedule("gone", "trades", 10, now - 5, deadline=now + 900)    # checkpoint without its coin
    assert t.schedule_pump(now) == 3
    queued = set()
    while (job := t.trade_queue.get(0)) is not None:
        queued.add(job.fn.args[2])
    assert queued == {"busy10", "nosnap", "busy60"}
    st = dict(t.store.db.execute("SELECT mint, state FROM checkpoints WHERE kind='trades'").fetchall())
    assert {m for m, v in st.items() if v == 3} == {"quiet10", "inst", "quiet60", "gone"}
    assert t.trade_queue.dropped["trades"] == 0
    t.store.close()


if __name__ == "__main__": run(globals())
