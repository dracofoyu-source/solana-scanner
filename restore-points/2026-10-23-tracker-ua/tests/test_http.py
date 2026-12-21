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


if __name__ == "__main__": run(globals())
