import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import tempfile
import requests
from tests._t import run
from tracker.config import XFEED_BACKOFF_S, XFEED_EVERY_S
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
    assert r["mint"] == MINT and r["ts"] == T - 9 and r["seen"] == T and r["user"] == "user1" and r["followers"] == 37604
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
    assert url.startswith("https://gmgn.ai/") and ("has_token", "true") in params and params == PARAMS


def test_a_page_of_only_new_tweets_is_counted_as_possibly_missed():
    d, store, logs, x = mk(Resp(body={"data": [tweet(1)]}), Resp(body={"data": [tweet(3), tweet(2)]}))
    x.step(T)                                                 # the first page is always all new: not counted
    x.step(T + 15)
    assert x.stats["full_pages"] == 1


def test_refusals_and_odd_answers_back_off_and_log_once_per_streak():
    d, store, logs, x = mk(Resp(403), Resp(200, bad=True), Resp(body={"nope": 1}),
                           requests.ConnectionError("down"), Resp(body={"data": [tweet(1)]}))
    assert [x.step(T + i) for i in range(5)] == [False, False, False, False, True]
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
    x.run()
    assert waits == [XFEED_EVERY_S, XFEED_BACKOFF_S, XFEED_BACKOFF_S] and x.stats["errors"] == 1
    assert any("RuntimeError: odd answer" in m for m in logs)


def test_it_sends_a_browser_identity():
    assert "Mozilla" in HEADERS["User-Agent"]
    d, store, logs, x = mk()
    assert x.session.headers["User-Agent"] == HEADERS["User-Agent"]


if __name__ == "__main__": run(globals())
