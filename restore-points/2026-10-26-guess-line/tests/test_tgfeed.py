import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import tempfile
import requests
from tests._t import run
from tests.test_xfeed import Resp, Session
from tracker.config import TG_BACKOFF_S, TG_EVERY_S, TG_RETRY_S, TG_URL
from tracker.dataset import _files, _read
from tracker.store import Store
from tracker.tgfeed import PARAMS, TgFeed, row_of
from tracker.xfeed import HEADERS

T = 1792285500.0
MINT = "6GmAFSYs4gk3FDao5FzzySQpPZaWsa4rUJHacpMpUNgx"


def call(i, chain="sol", ca=MINT, channel=-1001, **kw):
    x = {"channel_id": channel, "message_id": 500 + i, "message_send_at": int(T - 100 + i),
         "channel_name": "Gems Hub", "channel_username": "gemshub", "channel_avatar": "", "channel_url": "",
         "channel_win_rate": "0.42", "channel_members_count": 12850, "featured": 1, "chain": chain,
         "token_address": ca, "symbol": "STONK", "icon": "", "price": "0.0001", "price_24h": "0.0002",
         "mcap": "98000.5", "content": f"ape {ca}"}
    x.update(kw)
    return x


def page(*calls):
    return Resp(body={"code": 0, "message": "success", "data": {"list": list(calls)}})


def mk(*answers, clock=lambda: T):
    d = pathlib.Path(tempfile.mkdtemp())
    store = Store(d, clock=clock)
    logs = []
    return d, store, logs, TgFeed(store, session=Session(*answers), log=logs.append, clock=clock, data_dir=d)


def saved(d, store):
    store.flush()
    return [r for p in _files(d, "tgcalls") for r in _read(p)]


def gaps(store):
    return [tuple(r) for r in store.db.execute("SELECT start, end, reason FROM gaps ORDER BY start")]


def test_row_of_keeps_solana_coin_calls_only():
    r = row_of(call(1), T)
    assert r == {"mint": MINT, "ts": T - 99, "seen": T, "channel_id": -1001, "msg_id": 501, "channel": "gemshub",
                 "channel_name": "Gems Hub", "members": 12850, "win_rate": 0.42, "featured": 1, "symbol": "STONK",
                 "mcap": 98000.5, "price": 0.0001, "text": f"ape {MINT}"}
    assert row_of(call(2, chain="bsc"), T) is None and row_of(call(3, ca=""), T) is None
    assert row_of(call(4, chain=None), T)["mint"] == MINT                # asked for Solana only: taken as Solana
    odd = row_of(call(5, message_send_at="soon", channel_win_rate="", content=None, mcap=None), T)
    assert odd["ts"] is None and odd["win_rate"] is None and odd["text"] == "" and odd["mcap"] is None
    assert len(row_of(call(6, content="x" * 2000), T)["text"]) == 500


def test_saves_new_calls_once_and_counts_other_chains():
    page1 = [call(3), call(2, chain="eth", ca="0xabc"), call(1)]
    page2 = [call(4), call(3, channel=-1002)] + page1          # same message number in another channel: a new call
    d, store, logs, x = mk(page(*page1), page(*page2))
    assert x.step(T) is True and x.step(T + 60) is True
    rows = saved(d, store)
    assert sorted((r["channel_id"], r["msg_id"]) for r in rows) == [(-1002, 503), (-1001, 501), (-1001, 503),
                                                                    (-1001, 504)]
    assert x.stats == {"polls": 2, "saved": 4, "skipped": 1, "full_pages": 0, "errors": 0}   # the eth call
    url, params = x.session.asked[0]
    assert url == TG_URL and params == PARAMS and ("chain", "sol") in params


def test_a_page_of_only_new_calls_is_counted_and_its_window_saved_as_a_gap():
    now = [T]
    later = page(call(9, message_send_at=int(T + 130)), call(8, message_send_at=int(T + 95)))
    d, store, logs, x = mk(page(call(1)), later, clock=lambda: now[0])
    for t in (T, T + 180):
        now[0] = t
        x.step(t)
    assert x.stats["full_pages"] == 1 and gaps(store) == [(T, T + 95, "tg")]


def test_blind_windows_go_into_the_gaps_table():
    now = [T]
    d, store, logs, x = mk(page(call(1)), Resp(403), page(call(2), call(1)), clock=lambda: now[0])
    for t in (T, T + 60, T + 180):
        now[0] = t
        x.step(t)
    assert gaps(store) == [(T, T + 180, "tg")]


def test_seen_is_when_the_answer_arrived():
    now = [T]

    class Slow(Session):
        def get(self, *a, **k):
            now[0] += 3
            return super().get(*a, **k)
    d = pathlib.Path(tempfile.mkdtemp())
    store = Store(d, clock=lambda: now[0])
    x = TgFeed(store, session=Slow(page(call(1))), log=lambda m: None, clock=lambda: now[0])
    x.step(T)
    assert saved(d, store)[0]["seen"] == T + 3


def test_a_broken_character_never_breaks_the_shared_save():
    odd = call(1, content="moon \ud83d", channel_name="a\udc00")       # half an emoji
    d, store, logs, x = mk(page(odd))
    store.append("snapshots", {"mint": "M", "ts": T}, T)
    x.step(T)
    rows = saved(d, store)
    assert rows[0]["text"].startswith("moon") and len([r for p in _files(d, "snapshots") for r in _read(p)]) == 1


def test_a_bad_saved_file_never_keeps_the_tracker_from_starting():
    import tracker.gmgnfeed as gf
    d = pathlib.Path(tempfile.mkdtemp())
    store = Store(d, clock=lambda: T)
    logs = []
    real = gf._files
    gf._files = lambda *a, **k: (_ for _ in ()).throw(OSError("disk"))
    try:
        x = TgFeed(store, session=Session(), log=logs.append, clock=lambda: T, data_dir=d)
    finally:
        gf._files = real
    assert x.seen == {} and any("tgfeed: couldn't read back" in m for m in logs)


def test_refusals_and_odd_answers_back_off_and_log_once_per_streak():
    d, store, logs, x = mk(Resp(403), Resp(200, bad=True), Resp(body={"data": {"list": None}}),
                           requests.ConnectionError("down"), page(call(1)))
    waits = []
    for i in range(5):
        x.step(T + i)
        waits.append(x.next_wait)
    assert waits == [TG_BACKOFF_S, TG_RETRY_S, TG_RETRY_S, TG_RETRY_S, TG_EVERY_S]
    assert x.stats["errors"] == 4 and x.stats["saved"] == 1
    assert len([m for m in logs if "didn't answer" in m]) == 1 and logs[0].startswith("tgfeed:")
    assert "HTTP 403" in logs[0] and "answers again (after 4 failed tries)" in logs[-1]


def test_a_restart_never_saves_a_call_twice():
    d, store, logs, x = mk(page(call(2), call(1)))
    x.step(T)
    store.flush()
    again = TgFeed(store, session=Session(page(call(3), call(2), call(1))), log=logs.append,
                   clock=lambda: T + 86400, data_dir=d)          # the next UTC day: yesterday's file is read back
    again.step(T + 86400)
    assert sorted(r["msg_id"] for r in saved(d, store)) == [501, 502, 503] and again.stats["saved"] == 1


def test_memory_of_seen_calls_is_bounded():
    d, store, logs, x = mk()
    for i in range(x.SEEN_MAX + 10):
        x._remember(f"id{i}")
    assert len(x.seen) == x.SEEN_MAX and "id0" not in x.seen


def test_run_waits_the_normal_interval_or_backs_off():
    d, store, logs, x = mk()
    waits, results = [], [True, False]

    class Stop:
        def __init__(self): self.n = 0
        def is_set(self): return self.n >= 2
        def wait(self, s): waits.append(s); self.n += 1
    x.step, x.stop = (lambda now: results.pop(0)), Stop()
    x.next_wait = TG_BACKOFF_S
    x.run()
    assert waits == [TG_EVERY_S, TG_BACKOFF_S]


def test_it_sends_a_browser_identity():
    d, store, logs, x = mk()
    assert x.session.headers == HEADERS and "Mozilla" in HEADERS["User-Agent"] and x.name == "tgfeed"


def test_polls_once_a_minute():
    # a page (20 calls) covered ~16 min on 18 Oct: half of that is above the 15-60 s range, so the 60 s cap
    assert TG_EVERY_S == 60 and TG_RETRY_S >= 15 and TG_BACKOFF_S >= TG_EVERY_S


if __name__ == "__main__": run(globals())
