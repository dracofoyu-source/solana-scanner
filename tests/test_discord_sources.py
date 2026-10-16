import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import requests
from tests._t import run
from discord_bot import texts
from discord_bot.limits import PerKeyLimit, TtlCache
from discord_bot.sources import DexClient, TrackerClient, is_known_coin, scan_info

PUMP = "E9uTKRzemitCqHivuL4d4MiRtY3hYUMrGTbJpEuXpump"
WALLET = "9sHpTfmVpCfP2zexRNK6j38NBchMv1RWpdXPK5NEcZan"
T = 1_800_000_000.0


class Resp:
    def __init__(self, status=200, data=None, text=None):
        self.status_code, self._data, self.text, self.headers = status, data, text or "", {}

    def json(self):
        if self._data is None:
            raise ValueError("not json")
        return self._data


class Session:
    """Answers by URL substring; counts calls."""
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append(url)
        for part, answer in self.routes.items():
            if part in url:
                if isinstance(answer, Exception):
                    raise answer
                return answer
        return Resp(404, {"error": "not found"})


def dex_pair(mint=PUMP, pc_ms=(T - 600) * 1000, vol=16000):
    return {"baseToken": {"address": mint, "name": "Salute Face", "symbol": "SALUTE"}, "dexId": "pumpswap",
            "pairAddress": "P" * 44, "priceUsd": "0.00004", "priceNative": "0.0000002", "marketCap": 42000, "fdv": 42000,
            "liquidity": {"usd": 15000}, "txns": {"m5": {"buys": 40, "sells": 10}}, "volume": {"h1": vol},
            "priceChange": {"m5": -3.5, "h1": 120}, "pairCreatedAt": pc_ms, "info": {"websites": [{"url": "x"}],
            "socials": [{"type": "twitter"}]}}


def tracker_coin(**kw):
    c = {"known": True, "mint": PUMP, "name": "Salute Face", "symbol": "SALUTE", "created": T - 900, "age_min": 15.0,
         "instant": False, "graduated_at": None, "grades": []}
    c.update(kw)
    return c


class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


def test_per_key_limit():
    lim = PerKeyLimit(5, 60)
    assert all(lim.allow("u1", T + i) for i in range(5)) and not lim.allow("u1", T + 10)
    assert lim.allow("u2", T + 10) and lim.allow("u1", T + 61)


def test_ttl_cache():
    c = TtlCache(60)
    c.put("k", 1, T)
    assert c.get("k", T + 59) == 1 and c.get("k", T + 61) is None


def test_dex_budget_never_waits():
    clock = Clock(100.0)
    s = Session({"dexscreener": Resp(200, [dex_pair()])})
    dex = DexClient(per_min=10, burst=2, session=s, clock=clock)
    got = [dex.token(PUMP) for _ in range(3)]
    assert got[0]["symbol"] == "SALUTE" and got[1] is not None and got[2] is None and len(s.calls) == 2
    s2 = Session({"dexscreener": Resp(429, None)})
    dex2 = DexClient(per_min=10, burst=2, session=s2, clock=clock)
    assert dex2.token(PUMP) is None
    clock.t += 59
    assert dex2.lookup(PUMP) == (None, "busy") and len(s2.calls) == 1        # blocked for 60 s after a 429
    clock.t += 8                                                            # block over + 6 s to refill 1 call (10/min)
    dex2.token(PUMP)
    assert len(s2.calls) == 2


def test_tracker_garbage_is_offline():
    for answer in (Resp(200, None, "<html>oops</html>"), requests.Timeout("slow"), Resp(200, ["a", "list"]), Resp(500, {})):
        t = TrackerClient(session=Session({"/api/": answer}))
        assert t.running() is None and t.coin(PUMP) is None, answer
    dex = DexClient(session=Session({"dexscreener": Resp(200, [dex_pair()])}), clock=Clock())
    off = TrackerClient(session=Session({"/api/": requests.ConnectionError("down")}))
    emb = scan_info(PUMP, off, dex, TtlCache(60), T)
    notes = dict(emb["fields"]).get("Notes", "")
    assert "the tracker is offline right now" in notes and dict(emb["fields"])["Market cap"] == "$42.0K"


def test_scan_info_notes():
    dex = DexClient(session=Session({"dexscreener": Resp(200, [dex_pair()])}), clock=Clock())
    grad = TrackerClient(session=Session({"/api/coin/": Resp(200, tracker_coin(graduated_at=T - 300))}))
    assert "graduated" in dict(scan_info(PUMP, grad, dex, TtlCache(60), T)["fields"])["Notes"]
    old_dex = DexClient(session=Session({"dexscreener": Resp(200, [dex_pair(pc_ms=(T - 400 * 86400) * 1000)])}), clock=Clock())
    known = TrackerClient(session=Session({"/api/coin/": Resp(200, tracker_coin())}))
    assert "old token, not a new launch" in dict(scan_info(PUMP, known, old_dex, TtlCache(60), T)["fields"])["Notes"]
    nowhere = TrackerClient(session=Session({"/api/coin/": Resp(200, {"known": False, "mint": WALLET})}))
    empty = DexClient(session=Session({"dexscreener": Resp(200, [])}), clock=Clock())
    assert texts.NOT_FOUND in dict(scan_info(WALLET, nowhere, empty, TtlCache(60), T)["fields"])["Notes"]
    s = Session({"/api/coin/": Resp(200, tracker_coin())})
    cache, tr = TtlCache(60), TrackerClient(session=s)
    scan_info(PUMP, tr, dex, cache, T)
    n = len(s.calls)
    scan_info(PUMP, tr, dex, cache, T + 30)
    assert len(s.calls) == n                                                 # cached: no new calls


def test_known_coin_when_tracker_offline():
    off = TrackerClient(session=Session({"/api/": requests.ConnectionError("down")}))
    assert is_known_coin(PUMP, off) and not is_known_coin(WALLET, off)
    on = TrackerClient(session=Session({"/api/coin/": Resp(200, {"known": True, "mint": WALLET})}))
    assert is_known_coin(WALLET, on)


if __name__ == "__main__": run(globals())
