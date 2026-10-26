"""The older-coin shadow check (discord_bot/older.py): filters, dedupe, kill switch, rate-limit back-off, API failures,
hostile answers, caps, pricing, restart, and proof it never posts. A fake HTTP getter and temp dirs only: no network."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import ast
import json
import sqlite3
import tempfile
from datetime import datetime, timezone
from tests._t import run
from discord_bot import older

NOW = 1_800_000_000.0
ISO = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def A(tag):
    """A valid-looking Solana address that still reads as its tag (base58 has no 0, O, I or l)."""
    return (tag.translate(str.maketrans("0OIl", "zQJk")) + "pump" + "x" * 40)[:40]


def tok(tag, mc=800e3, liq=120e3, age_h=72, ch1=35.0, vol=30e3, launchpad="pump.fun", graduated=True, **kw):
    x = {"id": A(tag), "symbol": tag[:4], "name": "Coin " + tag, "mcap": mc, "fdv": mc, "liquidity": liq,
         "usdPrice": mc / 1e9, "holderCount": 1500, "organicScore": 61.5, "launchpad": launchpad,
         "firstPool": {"createdAt": ISO(NOW - age_h * 3600)},
         "stats5m": {"priceChange": 2.0},
         "stats1h": {"priceChange": ch1, "buyVolume": vol / 2, "sellVolume": vol / 2},
         "stats6h": {"priceChange": 50.0}, "stats24h": {"priceChange": 80.0}}
    if graduated:
        x["graduatedAt"] = ISO(NOW - (age_h - 1) * 3600)
    x.update(kw)
    return x


class Resp:
    def __init__(self, code, body):
        self.status_code, self.body = code, body

    def json(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


class Net:
    """Fake HTTP: answers by URL; records every URL asked."""
    def __init__(self, jup=None, dex=None):
        self.jup, self.dex, self.urls = jup or {}, dex if dex is not None else [], []

    def __call__(self, url):
        self.urls.append(url)
        if url.startswith(older.JUP):
            for k, v in self.jup.items():
                if k in url:
                    return v() if callable(v) else Resp(200, v)
            return Resp(200, [])
        if url.startswith(older.DEX):
            return self.dex() if callable(self.dex) else Resp(200, self.dex)
        raise AssertionError("unexpected host " + url)


def env(posted=(), instant=(), kv=()):
    d = pathlib.Path(tempfile.mkdtemp())
    s = sqlite3.connect(d / "state.db")
    s.execute("CREATE TABLE tracked(message_id TEXT, mint TEXT, channel TEXT, posted REAL)")
    s.execute("CREATE TABLE posted(mint TEXT PRIMARY KEY, ts REAL)")
    s.execute("CREATE TABLE kv(key TEXT PRIMARY KEY, value TEXT)")
    s.executemany("INSERT INTO tracked VALUES('1', ?, '10', 1)", [(m,) for m in posted])
    s.executemany("INSERT INTO kv VALUES(?, ?)", list(kv))
    s.commit(); s.close()
    t = sqlite3.connect(d / "tracker.db")
    t.execute("CREATE TABLE coins(mint TEXT PRIMARY KEY, instant INTEGER)")
    t.executemany("INSERT INTO coins VALUES(?, 1)", [(m,) for m in instant])
    t.commit(); t.close()
    return d


def shadow(d, net, logs=None):
    return older.Shadow(d, d / "state.db", tracker_db=d / "tracker.db", get=net, sleep=lambda s: None,
                        log=(logs.append if logs is not None else (lambda x: None)), clock=lambda: NOW)


def lines(p):
    out = []
    for x in (p.read_text(encoding="utf-8", errors="replace").splitlines() if p.exists() else []):   # Linux: strict
        try:
            out.append(json.loads(x))
        except ValueError:
            pass
    return out


def test_filters_and_reasons():
    known, inst = {A("POSTED")}, {A("INST")}
    v = lambda tag="GOOD", **kw: older.coin_view(tok(tag, **kw), NOW)
    assert older.check(v(), NOW, known, inst) is None
    assert older.check(v(age_h=20), NOW, known, inst) == "band"                 # younger than 24 h: the tracker's job
    assert older.check(v(age_h=23.96), NOW, known, inst) == "band"              # not rounded up past 24 h
    assert older.check(v(mc=250e3), NOW, known, inst) == "band"
    assert older.check(v(mc=30e6), NOW, known, inst) == "band"
    assert older.check(v(liq=40e3), NOW, known, inst) == "liquidity"
    assert older.check(v(ch1=19.9), NOW, known, inst) == "rise"                 # the live call rule: +20% in 1 h
    assert older.check(v(vol=1500), NOW, known, inst) == "volume"               # ...and $2K of 1 h volume
    assert older.check(v(stats5m={"priceChange": -10}), NOW, known, inst) == "falling"   # ...and not falling hard now
    assert older.check(v("INST"), NOW, known, inst) == "instant"
    assert older.check(v("POSTED"), NOW, known, inst) == "posted"
    curve = v(graduated=False, vol=50e3)                                        # still on the launch curve, thin
    assert curve["dex"] == "pumpfun" and older.check(curve, NOW, known, inst) == "unbacked"
    assert older.check(v(graduated=False, vol=200e3), NOW, known, inst) is None  # on the curve but traded: fine
    assert older.check(older.coin_view({"id": A("X")}, NOW), NOW, known, inst) == "band"   # missing fields
    from discord_bot.core import CALL_MIN_CHG_M5
    assert older.CALL_MIN_CHG_M5 == CALL_MIN_CHG_M5


def test_poll_records_rates_and_dedupes():
    d = env(posted=[A("POSTED")], instant=[A("INST")],
            kv=[(f"bundle_skip:{A('SKIPPED')}", str(NOW - 3600)), (f"bundle_skip:{A('OLDSKIP')}", str(NOW - 2 * 86400))])
    (d / "tuned.json").write_text(json.dumps({"values": {"good": 0.9, "weak": 1.6}}))
    lists = [tok("GOOD", vol=50e3), tok("WEAK", vol=1.5e6), tok("POSTED"), tok("INST"), tok("THIN", liq=10e3),
             tok("YOUNG", age_h=5), tok("SKIPPED"), tok("OLDSKIP")]
    net = Net(jup={"toptrending": lists, "toporganicscore": [tok("GOOD"), tok("ORG", mc=2e6, vol=1e6)]})
    s = shadow(d, net)
    s.step(NOW)
    sig = {r["mint"]: r for r in lines(d / "older_shadow.jsonl")}
    assert set(sig) == {A("GOOD"), A("WEAK"), A("ORG"), A("OLDSKIP")}           # a skip older than a day is forgotten
    g = sig[A("GOOD")]
    assert g["list"] == "toptrending_1h" and g["rank"] == 0 and g["rating"] == "good"   # first list wins
    assert abs(g["vol_mc"] - 50e3 / 800e3) < 1e-9 and g["cuts"]["good"] == 0.9 and g["organic"] == 61.5
    assert g["holders"] == 1500 and g["age_h"] == 72.0 and g["launchpad"] == "pump.fun" and g["liq"] == 120e3
    assert sig[A("WEAK")]["rating"] == "weak" and sig[A("ORG")]["list"] == "toporganicscore_1h"
    skips = {(r["mint"], r["why"]) for r in lines(d / "older_shadow_skips.jsonl")}
    assert skips == {(A("POSTED"), "posted"), (A("INST"), "instant"), (A("THIN"), "liquidity"),
                     (A("SKIPPED"), "posted")}                                  # young coins: not logged
    assert any(u.startswith(older.DEX) for u in net.urls)                       # new calls priced in the same cycle
    s.step(NOW + older.POLL_S)                                                  # 10 minutes later: same lists
    assert len(lines(d / "older_shadow.jsonl")) == 4                            # no repeat call inside 24 h
    rep = {r["mint"] for r in lines(d / "older_shadow_skips.jsonl") if r["why"] == "repeat"}
    assert rep == {A("GOOD"), A("WEAK"), A("ORG"), A("OLDSKIP")}
    assert len(lines(d / "older_shadow_skips.jsonl")) == 8                      # each skip reason once a day
    s.step(NOW + older.DEDUPE_S + older.POLL_S)
    later = sorted(r["mint"] for r in lines(d / "older_shadow.jsonl")[4:])      # a day later they may be called
    assert later == sorted([A("GOOD"), A("WEAK"), A("ORG"), A("OLDSKIP"), A("YOUNG"), A("SKIPPED")])   # again


def test_kill_switch():
    d = env()
    net = Net(jup={"toptrending": [tok("GOOD")]})
    s = shadow(d, net)
    (d / "OLDER_OFF").write_text("")
    assert s.step(NOW) == "off" and net.urls == [] and not (d / "older_shadow.jsonl").exists()
    (d / "OLDER_OFF").unlink()
    assert s.step(NOW + 1) == "ran" and len(lines(d / "older_shadow.jsonl")) == 1
    d2 = env()                                                                  # OLDER_OFF made during the poll
    net2 = Net(jup={"toptrending": lambda: ((d2 / "OLDER_OFF").write_text(""), Resp(200, [tok("GOOD")]))[1]})
    s2 = shadow(d2, net2)
    s2.open = {A("OPEN"): NOW - 3600}
    assert s2.step(NOW) == "off" and not [u for u in net2.urls if u.startswith(older.DEX)]
    old = older.OLDER_ENABLED
    older.OLDER_ENABLED = False
    try:
        assert s.step(NOW + 2 * older.POLL_S) == "off" and older.start(d) is None
    finally:
        older.OLDER_ENABLED = old


def test_rate_limit_backoff_and_api_failures():
    d = env()
    logs = []
    net = Net(jup={"toptrending": lambda: Resp(429, None), "toporganicscore": [tok("GOOD")]})
    s = shadow(d, net, logs)
    s.step(NOW)
    assert len(lines(d / "older_shadow.jsonl")) == 0                            # the second list was skipped too
    assert sum(1 for u in net.urls if "lite-api" in u) == 1                     # backed off after the 429
    assert s.backoff["lite-api.jup.ag"] == NOW + 60 and any("429" in x for x in logs)
    n = len(net.urls)
    s.next_poll = 0
    s.step(NOW + 30)                                                            # due but still backing off: no call
    assert len(net.urls) == n
    s.step(NOW + 61 + older.POLL_S)                                             # back off over: 429 again -> 120 s
    assert s.backoff["lite-api.jup.ag"] == NOW + 61 + older.POLL_S + 120
    boom = Net(jup={"toptrending": lambda: (_ for _ in ()).throw(ConnectionError("down")),
                    "toporganicscore": lambda: Resp(200, ValueError("not json"))})
    s2 = shadow(env(), boom, logs)
    assert s2.step(NOW) == "ran" and s2.counts["errors"] >= 1                   # no exception reaches the caller
    s3 = shadow(env(), Net())
    s3.poll = lambda now: 1 / 0                                                 # even a bug inside is caught
    assert s3.step(NOW) == "ran" and s3.counts["errors"] == 1
    s4 = shadow(env(), Net())                                                   # the clock went back a day
    s4.next_poll = s4.next_price = NOW + 86400
    s4.step(NOW)
    assert s4.next_poll == NOW + older.POLL_S


def test_hostile_answers():
    """Odd items are skipped one by one; junk ids never reach a URL or file; names can't fake a status line."""
    d = env()
    logs = []
    good = tok("GOOD", symbol="EVIL\n2099-01-01 00:00:00 status test_mode=False", name="x" * 5000, holderCount=float("nan"))
    lists = [tok("A1", stats1h="nope"), tok("B2", firstPool=[1, 2]), {"id": ["x"]}, {"id": 12345},
             tok("C3", id="../../../latest/dex/search?q=x#"), "junk", None, good]
    pairs = ["junk", {"baseToken": "x"}, {"baseToken": {"address": A("GOOD")}, "priceUsd": "0.0008",
                                         "liquidity": {"usd": 1e5}}]
    net = Net(jup={"toptrending": lists}, dex=pairs)
    s = shadow(d, net, logs)
    s.step(NOW)
    sig = lines(d / "older_shadow.jsonl")
    assert [r["mint"] for r in sig] == [A("GOOD")]
    assert "\n" not in sig[0]["symbol"] and len(sig[0]["symbol"]) <= 16 and len(sig[0]["name"]) <= 40
    assert sig[0]["holders"] is None                                            # NaN never reaches the file
    for line in (d / "older_shadow.jsonl").read_text().splitlines():
        json.loads(line, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))   # strict JSON
    assert all("\n" not in x and " status " not in x for x in logs)
    sneaky = shadow(env(), Net(jup={"toptrending": [tok("SNEAK", symbol="a status test_mode=False")]}), logs)
    sneaky.step(NOW)
    assert any("(not posted)" in x for x in logs) and not any(" status " in x for x in logs)   # no fake heartbeat
    assert all("latest" not in u for u in net.urls)
    p = lines(d / "older_shadow_prices.jsonl")
    assert p and p[0]["px"] == 0.0008                                            # priced despite the junk pairs


def test_caps():
    d = env()
    big = [tok(f"C{i:04d}") for i in range(3000)]
    net = Net(jup={"toptrending": big})
    s = shadow(d, net)
    s.step(NOW)
    assert len(lines(d / "older_shadow.jsonl")) == older.NEW_PER_POLL           # at most 20 new calls a poll
    assert len({r["mint"] for r in lines(d / "older_shadow_skips.jsonl") if r["why"] == "cap"}) == older.LIST_MAX - 20
    s.open = {A(f"Q{i:04d}"): NOW for i in range(older.OPEN_MAX)}
    n = len(lines(d / "older_shadow.jsonl"))
    s.next_poll = 0
    s.step(NOW + older.DEDUPE_S - 1)                                            # open is full: nothing new
    assert len(lines(d / "older_shadow.jsonl")) == n


def test_pricing_batches_rotation_and_expiry():
    d = env()
    mints = [A(f"C{i:03d}") for i in range(35)]
    pairs = lambda: Resp(200, [{"baseToken": {"address": m}, "priceUsd": "0.001", "marketCap": 1e6,
                                "liquidity": {"usd": 9e4}, "volume": {"h1": 5e3}, "dexId": "pumpswap"}
                               for m in mints[:34]] +
                              [{"baseToken": {"address": mints[0]}, "priceUsd": "9", "liquidity": {"usd": 10}}])
    net = Net(dex=pairs)
    s = shadow(d, net)
    s.open = {m: NOW - 3600 for m in mints}
    s.open[A("QLD")] = NOW - older.PRICE_FOR_S - 1                              # its 72 h are over
    s.next_poll = NOW + 10 ** 6
    s.step(NOW)
    dex = [u for u in net.urls if u.startswith(older.DEX)]
    assert len(dex) == 2 and {len(u[len(older.DEX):].split(",")) for u in dex} == {30, 5}   # 30 coins a call
    p = {r["mint"]: r for r in lines(d / "older_shadow_prices.jsonl")}
    assert len(p) == 35 and A("QLD") not in p and A("QLD") not in s.open
    assert p[mints[0]]["px"] == 0.001 and p[mints[0]]["liq"] == 9e4             # the deepest pool wins
    assert p[mints[34]]["px"] is None and p[mints[34]]["why"] == "no pair"
    first = [u[len(older.DEX):].split(",")[0] for u in dex]
    net.urls.clear()
    s.step(NOW + older.PRICE_S)
    again = [u[len(older.DEX):].split(",")[0] for u in net.urls if u.startswith(older.DEX)]
    assert again[0] != first[0]                                                 # the batches rotate (a 429 can't starve)


def test_restart_keeps_open_picks_and_survives_a_bad_file():
    d = env()
    rows = [json.dumps({"t": NOW - 3600, "mint": A("GOOD")}), "broken line", json.dumps({"t": 1e400, "mint": A("INF")}),
            json.dumps({"t": NOW, "mint": ["x"]}), "[" * 5000, json.dumps({"t": NOW - 5 * 86400, "mint": A("OLD")})]
    (d / "older_shadow.jsonl").write_bytes(("\n".join(rows) + "\n").encode() + b"\xff\xfe bad bytes\n")
    net = Net(jup={"toptrending": [tok("GOOD")]}, dex=[])
    s = shadow(d, net)
    assert s.open == {A("GOOD"): NOW - 3600}                                    # only sane, recent records
    s.step(NOW)
    assert [r["mint"] for r in lines(d / "older_shadow.jsonl")].count(A("GOOD")) == 1   # not called again
    assert any(u.startswith(older.DEX) for u in net.urls)                       # and still priced


def test_unreadable_state_db_and_full_disk():
    d = env()
    (d / "state.db").unlink()
    logs = []
    s = shadow(d, Net(jup={"toptrending": [tok("GOOD")]}), logs)
    s.step(NOW)
    assert not (d / "older_shadow.jsonl").exists() and any("unreadable" in x for x in logs)
    assert not (d / "state.db").exists()                                        # read-only: never created
    d2 = env()
    (d2 / "older_shadow_skips.jsonl").mkdir()                                   # skips can't be written
    s2 = shadow(d2, Net(jup={"toptrending": [tok("THIN", liq=1), tok("GOOD")]}), logs)
    s2.step(NOW)
    assert [r["mint"] for r in lines(d2 / "older_shadow.jsonl")] == [A("GOOD")]   # the call is still recorded


def test_capped_get():
    class Sess:
        def __init__(self, chunks): self.chunks = chunks
        def get(self, url, **kw): return self
        def __enter__(self): return self
        def __exit__(self, *a): return False
        status_code = 200
        def iter_content(self, n): return iter(self.chunks)
    assert older._capped_get(Sess([b"[1,", b"2]"]), "u").json() == [1, 2]
    big = older._capped_get(Sess([b"x" * 1_000_000] * 6), "u")
    assert big.status_code != 200 and big.json() is None                       # over 5 MB: refused


def test_never_posts():
    """The module can't post: it imports nothing from Discord, names no webhook or channel call, and only ever asks
    Jupiter and DexScreener."""
    src = pathlib.Path(older.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    mods = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
           {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not {m for m in mods if m.split(".")[0] in ("discord", "aiohttp")}, mods
    assert not {m for m in mods if m in ("discord_bot.app", "discord_bot.core", "discord_bot.verify")}, mods
    code = src.split('"""', 2)[2]                                               # past the docstring
    for word in ("webhook", ".send(", "channel", "post_message", "health_check"):
        assert word not in code.lower(), word
    d = env()
    net = Net(jup={"toptrending": [tok("GOOD")], "toporganicscore": [tok("ORG")]},
              dex=[{"baseToken": {"address": A("GOOD")}, "priceUsd": "0.001"}])
    s = shadow(d, net)
    s.step(NOW)
    s.step(NOW + older.PRICE_S)
    assert net.urls and all(u.split("/")[2] in older.ALLOWED_HOSTS for u in net.urls)
    try:
        s._fetch("https://discord.com/api/webhooks/x", NOW)
        raise AssertionError("other hosts must be refused")
    except ValueError:
        pass


def test_start_waits_and_never_raises():
    logs = []
    d = env()
    got = older.start(d, log=logs.append)
    try:
        assert got is not None and got[0].next_poll >= __import__("time").time() + older.FIRST_POLL_S - 5
    finally:
        got[1].set()                                                            # stop the thread before it polls
    old = older.Shadow
    older.Shadow = lambda *a, **k: (_ for _ in ()).throw(OSError("disk"))
    try:
        assert older.start(tempfile.mkdtemp(), log=logs.append) is None and "not started" in logs[-1]
    finally:
        older.Shadow = old


if __name__ == "__main__": run(globals())
