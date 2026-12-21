import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import tempfile
import requests
from tests._t import run
from tracker.config import XFEED_BACKOFF_S, XFEED_EVERY_S, XFEED_RETRY_S
from tracker.dataset import _files, _read
from tracker.store import Store
from tracker.xfeed import HEADERS, PARAMS, SEEN_MAX, XFeed, row_of

T = 1792285500.0
MINT = "6GmAFSYs4gk3FDao5FzzySQpPZaWsa4rUJHacpMpUNgx"


def tweet(i, chain="sol", ca=MINT, **kw):
    x = {"id": f"t{i}", "tweet_id": str(1000 + i), "tw_type": "tweet", "tw_timestamp": str(int((T - 10 + i) * 1000)),
         "tw_token_type": "ca", "user_tags": ["kol"],
         "user": {"screen_name": f"user{i}", "twitter_user_id": str(i), "followers": 37604, "verified_type": "blue"},
         "content": {"text": f"look at this {ca}"},
         "token": {"chain": chain, "symbol": "STONK", "ca": ca, "price": "0.105", "mcap": "83284647.03"}}
    x.update(kw)
    return x


class Resp:
    def __init__(self, code=200, body=None, bad=False):
        self.status_code, self.body, self.bad = code, body, bad

    def json(self):
        if self.bad:
            raise ValueError("not json")
        return self.body


class Session:
    """Answers each GET with the next queued response; records what was asked."""
    def __init__(self, *answers):
        self.answers, self.asked, self.headers = list(answers), [], {}

    def get(self, url, params=None, timeout=None):
        self.asked.append((url, params))
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def mk(*answers):
    d = pathlib.Path(tempfile.mkdtemp())
    store = Store(d, clock=lambda: T)
    logs = []
    return d, store, logs, XFeed(store, session=Session(*answers), log=logs.append, clock=lambda: T, data_dir=d)


def saved(d, store):
    store.flush()
    return [r for p in _files(d, "xcalls") for r in _read(p)]


def test_row_of_keeps_solana_coin_tweets_only():
    r = row_of(tweet(1), T)
    assert r["mint"] == MINT and r["ts"] == T - 9 and r["seen"] == T and r["user"] == "user1"
    assert r["followers"] == 37604
    rep = row_of(tweet(7, tw_type="reply", source_id="999", source_user={"screen_name": "dev", "followers": 12},
                       source_quoted_tweet_id="888", source_quoted_user={"screen_name": "caller"}), T)
    assert (rep["source_id"], rep["source_user"], rep["source_followers"], rep["quoted_id"], rep["quoted_user"]) == \
        ("999", "dev", 12, "888", "caller")                   # a reply keeps what it points at
    assert r["tags"] == ["kol"] and r["type"] == "tweet" and r["symbol"] == "STONK" and abs(r["mcap"] - 83284647.03) < 1
    assert r["text"].startswith("look at this") and r["verified"] == "blue"
    assert row_of(tweet(2, chain="bsc"), T) is None and row_of(tweet(3, ca=""), T) is None
    assert row_of(tweet(4, token=None), T) is None
    odd = row_of(tweet(5, tw_timestamp="soon", user=None, content=None), T)
    assert odd["ts"] is None and odd["user"] is None and odd["text"] == "" and odd["followers"] is None
    assert len(row_of(tweet(6, content={"text": "x" * 2000}), T)["text"]) == 500


def test_saves_new_solana_tweets_once_and_counts_the_rest():
    page1 = [tweet(3), tweet(2, chain="eth", ca="0xabc"), tweet(1)]
    page2 = [tweet(4)] + page1                                # one new, three seen
    d, store, logs, x = mk(Resp(body={"data": page1}), Resp(body={"data": page2}))
    assert x.step(T) is True and x.step(T + 15) is True
    rows = saved(d, store)
    assert sorted(r["id"] for r in rows) == ["t1", "t3", "t4"]          # the eth tweet isn't saved
    assert x.stats == {"polls": 2, "saved": 3, "other_chains": 1, "full_pages": 0, "errors": 0}
    url, params = x.session.asked[0]
    assert url.startswith("https://gmgn.ai/") and ("has_token", "true") in params and ("chain", "sol") in params
    assert params == PARAMS


def gaps(store):
    return [tuple(r) for r in store.db.execute("SELECT start, end, reason FROM gaps ORDER BY start")]


def test_a_page_of_only_new_tweets_is_counted_and_its_window_saved_as_a_gap():
    d, store, logs, x = mk(Resp(body={"data": [tweet(1)]}), Resp(body={"data": [tweet(3), tweet(2)]}))
    x.step(T)                                                 # the first page is always all new: not counted
    x.step(T + 15)
    assert x.stats["full_pages"] == 1
    assert gaps(store) == []          # the clock is fixed at T and these tweets are older: no window to record


def test_blind_windows_go_into_the_gaps_table():
    now = [T]
    d = pathlib.Path(tempfile.mkdtemp())
    store = Store(d, clock=lambda: now[0])
    x = XFeed(store, session=Session(Resp(body={"data": [tweet(1)]}), Resp(500), Resp(500),
                                     Resp(body={"data": [tweet(2), tweet(1)]}),
                                     Resp(body={"data": [{**tweet(9), "tw_timestamp": str(int((T + 100) * 1000))},
                                                         {**tweet(8), "tw_timestamp": str(int((T + 90) * 1000))}]})),
              log=lambda m: None, clock=lambda: now[0], data_dir=d)
    for t in (T, T + 15, T + 45, T + 75, T + 120):
        now[0] = t
        x.step(t)
    # GMGN silent from the last answer (T) to the next (T+75); then a page of only new tweets reaching back to T+90
    assert gaps(store) == [(T, T + 75, "xfeed"), (T + 75, T + 90, "xfeed")]


def test_seen_is_when_the_answer_arrived():
    now = [T]

    class Slow(Session):
        def get(self, *a, **k):
            now[0] += 4                                       # the request took 4 s
            return super().get(*a, **k)
    d = pathlib.Path(tempfile.mkdtemp())
    store = Store(d, clock=lambda: now[0])
    x = XFeed(store, session=Slow(Resp(body={"data": [tweet(1)]})), log=lambda m: None, clock=lambda: now[0])
    x.step(T)
    assert saved(d, store)[0]["seen"] == T + 4


def test_a_broken_character_never_breaks_the_shared_save():
    odd = tweet(1, content={"text": "moon \ud83d"}, user={"screen_name": "a\udc00"})     # half an emoji
    d, store, logs, x = mk(Resp(body={"data": [odd]}))
    store.append("snapshots", {"mint": "M", "ts": T}, T)      # other data waiting in the same buffer
    x.step(T)
    rows = saved(d, store)
    assert rows[0]["text"].startswith("moon") and len([r for p in _files(d, "snapshots") for r in _read(p)]) == 1


def test_a_bad_saved_file_never_keeps_the_tracker_from_starting():
    import tracker.xfeed as xf
    d = pathlib.Path(tempfile.mkdtemp())
    store = Store(d, clock=lambda: T)
    logs = []
    real = xf._files
    xf._files = lambda *a, **k: (_ for _ in ()).throw(OSError("disk"))
    try:
        x = XFeed(store, session=Session(), log=logs.append, clock=lambda: T, data_dir=d)
    finally:
        xf._files = real
    assert x.seen == {} and any("couldn't read back" in m for m in logs)


def test_refusals_and_odd_answers_back_off_and_log_once_per_streak():
    d, store, logs, x = mk(Resp(403), Resp(200, bad=True), Resp(body={"nope": 1}),
                           requests.ConnectionError("down"), Resp(body={"data": [tweet(1)]}))
    waits = []
    for i in range(5):
        x.step(T + i)
        waits.append(x.next_wait)
    assert waits == [XFEED_BACKOFF_S, XFEED_RETRY_S, XFEED_RETRY_S, XFEED_RETRY_S, XFEED_EVERY_S]   # refusal: long
    assert x.stats["errors"] == 4 and x.stats["saved"] == 1
    assert len([m for m in logs if "didn't answer" in m]) == 1 and "HTTP 403" in logs[0]
    assert "answers again (after 4 failed tries)" in logs[-1]


def test_a_restart_never_saves_a_tweet_twice():
    d, store, logs, x = mk(Resp(body={"data": [tweet(2), tweet(1)]}))
    x.step(T)
    store.flush()
    again = XFeed(store, session=Session(Resp(body={"data": [tweet(3), tweet(2), tweet(1)]})), log=logs.append,
                  clock=lambda: T + 60, data_dir=d)                # a new process reads back what's saved
    again.step(T + 60)
    assert sorted(r["id"] for r in saved(d, store)) == ["t1", "t2", "t3"] and again.stats["saved"] == 1


def test_memory_of_seen_tweets_is_bounded():
    d, store, logs, x = mk()
    for i in range(SEEN_MAX + 10):
        x._remember(f"id{i}")
    assert len(x.seen) == SEEN_MAX and "id0" not in x.seen and f"id{SEEN_MAX + 9}" in x.seen


def test_run_waits_the_normal_interval_or_backs_off_and_survives_a_crash():
    d, store, logs, x = mk()
    waits, results = [], [True, False]

    def step(now):
        if not results:
            raise RuntimeError("odd answer")
        return results.pop(0)

    class Stop:
        def __init__(self): self.n = 0
        def is_set(self): return self.n >= 3
        def wait(self, s): waits.append(s); self.n += 1
    x.step, x.stop = step, Stop()
    x.next_wait = XFEED_BACKOFF_S                             # as a refusal would leave it
    x.run()
    assert waits == [XFEED_EVERY_S, XFEED_BACKOFF_S, XFEED_RETRY_S] and x.stats["errors"] == 1
    assert any("RuntimeError: odd answer" in m for m in logs)


def test_it_sends_a_browser_identity():
    assert "Mozilla" in HEADERS["User-Agent"]
    d, store, logs, x = mk()
    assert x.session.headers["User-Agent"] == HEADERS["User-Agent"]


if __name__ == "__main__": run(globals())
