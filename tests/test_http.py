import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import requests
from tests._t import run
from tracker.http import Http


class Resp:
    def __init__(self, status, body="", headers=None, data=None):
        self.status_code, self.text, self.headers, self._data = status, body, headers or {}, data

    def json(self):
        if self._data is None:
            raise ValueError("not json")
        return self._data


class FakeSession:
    def __init__(self, script):
        self.script, self.calls = list(script), 0

    def get(self, url, params=None, timeout=None):
        self.calls += 1
        r = self.script.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class FakeBucket:
    def __init__(self): self.waits, self.blocks = 0, []
    def wait(self): self.waits += 1
    def block_for(self, s): self.blocks.append(s)


def make(script):
    b = FakeBucket(); s = FakeSession(script)
    return Http({"x.test": b}, session=s, log=lambda *a: None), b, s


def test_ok_json():
    h, b, s = make([Resp(200, '{"a":1}', data={"a": 1})])
    assert h.get_json("https://x.test/p") == (200, {"a": 1})
    assert h.stats["x.test"]["calls"] == 1 and b.waits == 1


def test_429_then_ok():
    h, b, s = make([Resp(429, "slow down", {"Retry-After": "5"}), Resp(200, "[]", data=[])])
    assert h.get_json("https://x.test/p") == (200, [])
    assert b.blocks == [7]
    assert h.stats["x.test"]["s429"] == 1


def test_429_retry_goes_at_retry_after_plus_2_and_the_next_call_a_full_interval_later():
    """30 Oct, the real bucket (candle lane, 8/min = 7.5 s): the refused call is retried exactly Retry-After + 2 s
    later, not a whole interval after that; the following call keeps the full 7.5 s after the retry."""
    from tracker.limiter import TokenBucket

    class Clock:
        t = 1000.0
        def now(self): return self.t
        def sleep(self, s): self.t += s
    c = Clock()
    times = []

    class TimedSession(FakeSession):
        def get(self, url, params=None, timeout=None):
            times.append(c.t)
            return super().get(url, params, timeout)
    s = TimedSession([Resp(429, "x", {"Retry-After": "4"}), Resp(200, "[]", data=[]), Resp(200, "[]", data=[])])
    h = Http({"x.test": TokenBucket(8, 1, clock=c.now, sleep=c.sleep)}, session=s, log=lambda *a: None)
    assert h.get_json("https://x.test/candles/m") == (200, [])
    assert h.get_json("https://x.test/candles/n") == (200, [])
    assert times == [1000.0, 1006.0, 1013.5]          # the call, its retry at 4 + 2 s, the next call 7.5 s later
    assert h.stats["x.test"]["s429"] == 1 and h.stats["x.test"]["calls"] == 3


def test_html_page_is_not_json():
    h, b, s = make([Resp(200, "<!doctype html><html>...")])
    assert h.get_json("https://x.test/p") == (200, None)
    assert h.stats["x.test"]["bad_json"] == 1


def test_three_429s_gives_up():
    h, b, s = make([Resp(429, "x"), Resp(429, "x"), Resp(429, "x"), Resp(200, "[]", data=[])])
    assert h.get_json("https://x.test/p") == (429, None)
    assert s.calls == 3
    assert b.blocks == [62, 62, 62]


def test_network_error():
    h, b, s = make([requests.ConnectionError("down")])
    assert h.get_json("https://x.test/p") == (0, None)
    assert h.stats["x.test"]["errors"] == 1


def test_a_lane_has_its_own_bucket_and_stats():
    """30 Oct: "<host>/<first path part>" with a bucket of its own is a lane (pump.fun's trade list); other paths on
    the host use the host's bucket. A 429 in one lane doesn't pause the other."""
    lane, host = FakeBucket(), FakeBucket()
    s = FakeSession([Resp(429, "x", {"Retry-After": "4"}), Resp(200, "[]", data=[]), Resp(200, "[]", data=[])])
    h = Http({"x.test": host, "x.test/trades": lane}, session=s, log=lambda *a: None)
    assert h.lane("https://x.test/trades/chain/M?limit=1") == "x.test/trades"
    assert h.lane("https://x.test/candles/chain/M") == "x.test" and h.lane("https://x.test/") == "x.test"
    assert h.lane("https://x.test/tradesX/M") == "x.test"
    assert h.get_json("https://x.test/candles/chain/M") == (200, [])
    assert host.blocks == [6] and host.waits == 2 and lane.waits == 0
    assert h.get_json("https://x.test/trades/chain/M") == (200, [])
    assert lane.waits == 1 and lane.blocks == []
    assert h.stats["x.test"]["s429"] == 1 and h.stats["x.test/trades"]["calls"] == 1


def test_host_without_bucket_not_limited():
    h, b, s = make([Resp(200, "[]", data=[])])
    assert h.get_json("https://other.test/p") == (200, [])
    assert b.waits == 0



class RealishBucket(FakeBucket):
    def __init__(self, ok): super().__init__(); self.ok = ok
    def try_take(self): return self.ok


def test_no_wait_single_try_for_on_demand_calls():
    b = RealishBucket(ok=False); s = FakeSession([Resp(200, "[]", data=[])])
    h = Http({"x.test": b}, session=s, log=lambda *a: None)
    assert h.get_json("https://x.test/p", wait=False) == (0, None) and s.calls == 0    # bucket empty: no call
    b.ok = True
    s.script = [Resp(429, "x", {"Retry-After": "5"}), Resp(200, "[]", data=[])]
    assert h.get_json("https://x.test/p", wait=False, max_tries=1) == (429, None)       # no 60 s wait, no retry
    assert s.calls == 1 and b.blocks == [7]


def test_own_session_sends_browser_headers():
    """22 Oct: pump.fun's edge answers 403 "Just a moment..." to python-requests' default User-Agent."""
    from tracker.http import HEADERS
    from tracker.xfeed import HEADERS as XFEED
    h = Http({}, log=lambda *a: None)
    assert h.session.headers["User-Agent"] == HEADERS["User-Agent"] == XFEED["User-Agent"]
    assert h.session.headers["User-Agent"].startswith("Mozilla/5.0") and h.session.headers["Accept"] == "application/json"
    s = FakeSession([])
    assert Http({}, session=s, log=lambda *a: None).session is s and not hasattr(s, "headers")   # a caller's session: as given


def test_other_statuses_counted_and_logged_at_most_every_10_minutes():
    logs, t = [], [1000.0]
    s = FakeSession([Resp(403, "<html>Just a moment...</html>")] * 3 + [Resp(404, "nope"), Resp(403, "x")])
    h = Http({"x.test": FakeBucket()}, session=s, log=logs.append, clock=lambda: t[0])
    for _ in range(3):
        assert h.get_json("https://x.test/p") == (403, None)          # same answer as before: status, no data
    assert s.calls == 3 and h.stats["x.test"]["s403"] == 3 and len(logs) == 1 and "http 403 x.test" in logs[0]
    assert h.get_json("https://x.test/p") == (404, None) and h.stats["x.test"]["s404"] == 1 and len(logs) == 2
    t[0] += 600
    assert h.get_json("https://x.test/p") == (403, None) and h.stats["x.test"]["s403"] == 4 and len(logs) == 3
    assert h.stats["x.test"]["errors"] == 0 and h.stats["x.test"]["bad_json"] == 0


def test_last_answer_headers_are_kept_lower_case():
    """Grading reads pump.fun's X-Degraded flag from here (29 Oct switch); what get_json returns is unchanged."""
    h, b, s = make([Resp(200, headers={"X-Degraded": "trade_api", "x-ratelimit-remaining": "599"}, data={"a": 1}),
                    requests.ConnectionError("down")])
    assert h.get_json("https://x.test/a") == (200, {"a": 1})
    assert h.last_headers == {"x-degraded": "trade_api", "x-ratelimit-remaining": "599"}
    assert h.get_json("https://x.test/a") == (0, None) and h.last_headers == {}   # no answer: no stale headers


CH = {"cf-mitigated": "challenge", "Server": "cloudflare"}


def challenged_http(script, t):
    logs = []
    s = FakeSession(script)
    return Http({"x.test": FakeBucket()}, session=s, log=logs.append, clock=lambda: t[0]), s, logs


def test_cloudflare_challenge_is_a_passing_failure_and_pauses_the_lane():
    """2 Nov 2026: pump.fun's edge challenges the server's IP. Status 0 (like a network error, so the grader keeps
    retrying), and after 5 in a row no request at all until the hourly test call."""
    from tracker import http as hmod
    t = [1000.0]
    h, s, logs = challenged_http([Resp(403, "Just a moment...", CH)] * 7, t)
    for _ in range(hmod.CHALLENGE_TRIP):
        assert h.get_json("https://x.test/p") == (0, None)
    assert s.calls == 5 and h.paused("x.test") and any("Cloudflare challenge 5 times" in m for m in logs)
    assert h.get_json("https://x.test/p") == (0, None) and s.calls == 5          # paused: nothing sent
    assert h.stats["x.test"]["paused"] == 1 and h.stats["x.test"]["challenge"] == 5
    t[0] += hmod.CHALLENGE_PAUSE_S
    assert h.get_json("https://x.test/p") == (0, None) and s.calls == 6          # the hourly test call, challenged
    assert h.get_json("https://x.test/p") == (0, None) and s.calls == 6          # paused again at once


def test_first_real_answer_resumes_the_lane():
    from tracker import http as hmod
    t = [1000.0]
    h, s, logs = challenged_http([Resp(403, "x", CH)] * 5 + [Resp(404, "no such coin"), Resp(200, "[]", data=[])], t)
    for _ in range(5):
        h.get_json("https://x.test/p")
    t[0] += hmod.CHALLENGE_PAUSE_S
    assert h.get_json("https://x.test/p") == (404, None)                         # pump.fun itself answered
    assert not h.paused("x.test") and any("answers again" in m for m in logs)
    assert h.get_json("https://x.test/p") == (200, []) and s.calls == 7


def test_plain_403_is_not_a_challenge_and_never_pauses():
    t = [1000.0]
    h, s, logs = challenged_http([Resp(403, "forbidden")] * 7, t)
    for _ in range(7):
        assert h.get_json("https://x.test/p") == (403, None)
    assert s.calls == 7 and not h.paused("x.test")


def test_challenges_must_be_in_a_row():
    t = [1000.0]
    h, s, logs = challenged_http([Resp(403, "x", CH)] * 4 + [Resp(200, "[]", data=[])] + [Resp(403, "x", CH)] * 4, t)
    for _ in range(9):
        h.get_json("https://x.test/p")
    assert s.calls == 9 and not h.paused("x.test")


if __name__ == "__main__": run(globals())
