"""candle-collect (collector/collect.py): parsers on saved real answers, malformed input, dedupe across restarts, UTC day
rollover, crash-cut lines, stop switches, the disk guard, poll back-off and websocket reconnects. Temp dirs only, no
network."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import asyncio
import gzip
import json
import tempfile
from tests._t import run
from collector import collect as C

FIX = json.loads((pathlib.Path(__file__).parent / "fixtures" / "collector_samples.json").read_text(encoding="utf-8"))
DAY0 = 1_792_972_800.0                     # 26 Oct 2026 00:00 UTC
ROOMY = lambda p: 1e12                     # the temp dir may be a small tmpfs (the server's /tmp: 1.9 GB)


class Clock:
    def __init__(self, t=DAY0 + 3600):
        self.t = t

    def __call__(self):
        return self.t


def tmp():
    return pathlib.Path(tempfile.mkdtemp())


def lines(p):
    return C._read(p)


def test_parsers_on_real_answers():
    rows = [r for m in FIX["pumpdev"] for r in C.parse_pumpdev(m)]
    kinds = {k[:2] for k, _ in rows}
    assert kinds == {"c:", "p:"} and all(r["mint"] == k[2:] for k, r in rows)
    c = next(r for k, r in rows if k.startswith("c:"))
    assert c["kind"] == "create" and c["creator"] and c["name"] and c["quote_mint"] and c["mc_quote"] > 0
    p = next(r for k, r in rows if k.startswith("p:"))
    assert p["kind"] == "pool" and p["pool"] and p["dex"]
    pf = C.parse_pumpfun(FIX["pumpfun"])
    assert len(pf) == 6 and all(r["created"] and r["created"] < 2e9 for _, r in pf)        # ms -> s
    jp = C.parse_jupiter(FIX["jupiter"])
    assert len(jp) == 6 and all(r["mint"] == k for k, r in jp) and any(r["holders"] for _, r in jp)
    ll = C.parse_launchlab(FIX["launchlab"])
    assert len(ll) == 4 and all(r["created"] and r["platform"] and r["pool"] for _, r in ll)


def test_malformed_input():
    for bad in ("not json", "[]", "null", json.dumps({"txType": "create", "mint": "../../x"}),
                json.dumps({"txType": "buy", "mint": "So11111111111111111111111111111111111111112"}),
                json.dumps({"data": "x"}), json.dumps({"txType": "create"})):
        assert C.parse_pumpdev(bad) == [], bad
    assert C.parse_pumpfun({"x": 1}) == [] and C.parse_pumpfun([None, "s", {"mint": 5}, {"mint": "short"}]) == []
    assert C.parse_jupiter("x") == [] and C.parse_launchlab({"data": {"rows": "x"}}) == [] and C.parse_launchlab(None) == []
    m = "So11111111111111111111111111111111111111112"
    j = C.parse_jupiter([{"id": m, "name": "x" * 5000, "holderCount": float("nan"), "tags": "notalist", "audit": 7}])
    assert len(j) == 1 and len(j[0][1]["name"]) == 80 and j[0][1]["holders"] is None and j[0][1]["tags"] is None


def test_dedupe_across_restarts_and_day_rollover():
    d, clk = tmp(), Clock()
    s = C.Store(d, "jupiter", clock=clk, free=ROOMY)
    rows = C.parse_jupiter(FIX["jupiter"])
    assert sum(s.add(k, r) for k, r in rows) == 6 and sum(s.add(k, r) for k, r in rows) == 0
    s.close()
    s2 = C.Store(d, "jupiter", clock=clk, free=ROOMY)                                       # restart, same day
    assert sum(s2.add(k, r) for k, r in rows) == 0
    clk.t += 86400                                                              # next UTC day
    k, r = rows[0]
    assert not s2.add(k, r)                                                      # still remembered (3 days)
    assert s2.add("NEWmintNEWmintNEWmintNEWmintNEWm1", {"mint": "NEWmintNEWmintNEWmintNEWmintNEWm1"})
    s2.close()
    day0, day1 = C.utc_day(DAY0), C.utc_day(DAY0 + 86400)
    assert not (d / "jupiter" / f"{day0}.jsonl").exists()                        # yesterday: gzipped, verified
    assert len(lines(d / "jupiter" / f"{day0}.jsonl.gz")) == 6
    assert len(lines(d / "jupiter" / f"{day1}.jsonl")) == 1
    assert all("rx" in x for x in lines(d / "jupiter" / f"{day0}.jsonl.gz"))
    clk.t += 3 * 86400                                                           # 4 days on: memory pruned
    s3 = C.Store(d, "jupiter", clock=clk, free=ROOMY)
    assert len(s3.seen) == 0 and (d / "jupiter" / f"{day1}.jsonl.gz").exists()   # a restart gzips old plain days too


def test_crash_cut_line_and_crash_mid_compress():
    d, clk = tmp(), Clock()
    s = C.Store(d, "pumpfun", clock=clk, free=ROOMY)
    rows = C.parse_pumpfun(FIX["pumpfun"])
    for k, r in rows[:3]:
        s.add(k, r)
    s.close()
    f = d / "pumpfun" / f"{C.utc_day(clk.t)}.jsonl"
    with open(f, "ab") as h:
        h.write(b'{"rx":1,"mint":"cut-in-the-mid')                               # a crash mid-write
    s2 = C.Store(d, "pumpfun", clock=clk, free=ROOMY)
    for k, r in rows[3:]:
        s2.add(k, r)
    s2.close()
    got = lines(f)
    assert len(got) == 6 and {x["mint"] for x in got} == {r["mint"] for _, r in rows}   # the cut line alone is lost
    day = C.utc_day(clk.t)
    gz = d / "pumpfun" / f"{day}.jsonl.gz"
    with gzip.open(gz, "wb") as h:                                              # crash after an earlier gzip: both exist
        h.write(f.read_bytes().split(b"\n")[0] + b"\n")
    C.compress_day(f)
    assert not f.exists() and len(lines(gz)) == 6                                # merged, no duplicate lines


def test_disk_guard():
    d = tmp()
    s = C.Store(d, "launchlab", clock=Clock(), free=lambda p: 1e9)
    rows = C.parse_launchlab(FIX["launchlab"])
    assert not any(s.add(k, r) for k, r in rows) and s.dropped == 4
    assert not list((d / "launchlab").glob("*.jsonl"))


class Fetch:
    def __init__(self, answers):
        self.answers, self.urls = list(answers), []

    async def __call__(self, url):
        self.urls.append(url)
        a = self.answers.pop(0) if self.answers else (200, [])
        if isinstance(a, Exception):
            raise a
        return a


def collector(d, fetch=None, ws=None, clk=None):
    async def nosleep(s):
        return None
    return C.Collector(d, clock=clk or Clock(), free=ROOMY, fetch=fetch, ws_connect=ws, sleep=nosleep)


def test_polls_second_page_failures_and_switches():
    d = tmp()
    pf = FIX["pumpfun"]
    f = Fetch([(200, pf), (200, []), (200, pf), (429, None), ConnectionError("down")])
    col = collector(d, fetch=f)
    assert asyncio.run(col.poll_once("pumpfun")) == 6
    assert len(f.urls) == 2 and "offset=50" in f.urls[1]                          # all new: the next page too
    assert asyncio.run(col.poll_once("pumpfun")) == 0 and len(f.urls) == 3        # nothing new: one call
    assert asyncio.run(col.poll_once("pumpfun")) is None and col.fails["pumpfun"] == 1   # 429
    assert asyncio.run(col.poll_once("pumpfun")) is None and col.stats["pumpfun"]["errors"] == 2   # raised
    (d / "OFF_jupiter").write_text("")
    assert col.off("jupiter") and not col.off("pumpfun") and not col.off()
    (d / "OFF").write_text("")
    assert col.off("pumpfun") and col.off()
    calls = []

    async def loop_once():                                                      # poll_loop while OFF: no fetch at all
        col.fetch = lambda url: calls.append(url)
        waits = []

        async def w(s):
            waits.append(s)
            col.stop.set()
        col._wait = w
        await col.poll_loop("jupiter")
        return waits
    assert asyncio.run(loop_once()) == [60] and calls == []
    col.close()


def test_backoff_and_ws_reconnects():
    assert C.backoff(1, 5, 300, rnd=lambda: 0.5) == 5 and C.backoff(4, 5, 300, rnd=lambda: 0.5) == 40
    assert C.backoff(30, 5, 300, rnd=lambda: 1.0) == 300 and C.backoff(30, 5, 300, rnd=lambda: 0.0) == 300   # capped after jitter
    assert C.backoff(10 ** 6, 5, 300) <= 300                                     # never overflows
    d = tmp()

    class WS:
        def __init__(self, msgs):
            self.msgs = list(msgs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def send_str(self, s):
            self.sent = s

        async def receive(self):
            if self.msgs:
                return self.msgs.pop(0)
            return type("M", (), {"type": C.aiohttp.WSMsgType.CLOSED, "data": None})()
    good = [type("M", (), {"type": C.aiohttp.WSMsgType.TEXT, "data": m})() for m in FIX["pumpdev"]]
    tries = []

    def connect(url):
        tries.append(url)
        if len(tries) == 1:
            raise OSError("refused")
        return WS(good)
    col = collector(d, ws=connect)
    waits = []

    async def w(s):
        waits.append(s)
        if len(waits) >= 3:
            col.stop.set()
    col._wait = w
    asyncio.run(col.ws_loop())
    st = col.stats["pumpdev"]
    assert st["reconnects"] == 3 and st["errors"] >= 2 and st["new"] >= 4           # refused, then data, then closed
    assert all(2.5 <= x <= 300 for x in waits)
    assert len(lines(d / "pumpdev" / f"{C.utc_day(Clock()())}.jsonl")) == st["new"]
    col.close()


def test_status_file():
    d = tmp()
    col = collector(d, fetch=Fetch([(200, FIX["jupiter"])]))
    asyncio.run(col.poll_once("jupiter"))
    st = col.status()
    saved = json.loads((d / "status.json").read_text())
    assert saved["sources"]["jupiter"]["new"] == 6 and saved["sources"]["jupiter"]["last_ok"] and "disk_free_gb" in saved
    assert set(saved["sources"]) == set(C.SOURCES) and st == saved
    col.close()


def test_http_reads_the_whole_body():
    """Review 26 Oct: content.read(n) returned only what was buffered, so big or chunked answers were 'bad json'."""
    from aiohttp import web
    big = FIX["pumpfun"] * 60                                                   # ~200 KB of JSON

    async def go():
        async def chunked(request):
            resp = web.StreamResponse()
            resp.enable_chunked_encoding()
            await resp.prepare(request)
            raw = json.dumps(big).encode()
            for i in range(0, len(raw), 7000):
                await resp.write(raw[i:i + 7000])
                await asyncio.sleep(0.001)
            await resp.write_eof()
            return resp

        async def huge(request):
            return web.Response(body=b"[" + b"1," * 3_000_000 + b"1]", content_type="application/json")
        app = web.Application()
        app.router.add_get("/c", chunked)
        app.router.add_get("/h", huge)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        try:
            async with C.aiohttp.ClientSession() as s:
                a = await C._http_fetch(s, f"http://127.0.0.1:{port}/c")
                b = await C._http_fetch(s, f"http://127.0.0.1:{port}/h")
        finally:
            await runner.cleanup()
        return a, b
    a, b = asyncio.run(go())
    assert a[0] == 200 and len(a[1]) == len(big) and b == ("too big", None)


def test_corrupt_gz_bad_rows_and_lock():
    d, clk = tmp(), Clock()
    jd = d / "jupiter"
    jd.mkdir()
    y = C.utc_day(clk.t - 86400)
    raw = gzip.compress(b"\n".join(json.dumps({"rx": 1, "mint": f"M{i:03d}" + "1" * 40}).encode() for i in range(300)))
    (jd / f"{y}.jsonl.gz").write_bytes(raw[:len(raw) // 2] + bytes([raw[len(raw) // 2] ^ 0xFF]) + raw[len(raw) // 2 + 1:])
    col = collector(d)                                                          # starts despite the damaged .gz
    (jd / f"{y}.jsonl").write_text(json.dumps({"rx": 2, "mint": "Z" * 40}) + "\n")
    C.compress_day(jd / f"{y}.jsonl")                                           # merge into a damaged .gz
    assert list(jd.glob(f"{y}.jsonl.gz.corrupt-*")) and len(lines(jd / f"{y}.jsonl.gz")) == 1   # set aside, not lost
    m = "So11111111111111111111111111111111111111112"
    rows = C.parse_jupiter([{"id": m, "name": "a\ud800b", "holderCount": int("9" * 400),
                             "audit": {"mintAuthorityDisabled": [[1] * 1000], "freezeAuthorityDisabled": float("nan")}},
                            {"id": "So11111111111111111111111111111111111111113", "name": "fine"}])
    r0 = rows[0][1]
    assert r0["holders"] is None and r0["mint_off"] is None and r0["freeze_off"] is None
    assert col.take("jupiter", rows) == 2                                        # the odd name is escaped, both written
    assert C._mint(m + "\n") is None                                            # an exact address, nothing after it
    col.close()
    if sys.platform != "win32":                                                 # flock: one collector per folder
        first = C._lock(d)
        assert first is not None and C._lock(d) is None
        first.close()


def test_never_posts_or_touches_others():
    src = (pathlib.Path(C.__file__)).read_text(encoding="utf-8")
    for word in ("discord", "webhook", "tracker", "settings.json", "live_config", "helius", "api-key", "apikey"):
        assert word not in src.lower().split('"""', 2)[2], word
    for host in ("pumpdev.io", "frontend-api-v3.pump.fun", "lite-api.jup.ag", "launch-mint-v1.raydium.io"):
        assert host in src


if __name__ == "__main__": run(globals())
