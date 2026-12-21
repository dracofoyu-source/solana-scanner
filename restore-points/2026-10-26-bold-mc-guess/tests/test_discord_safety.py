"""The safety report reader (discord_bot/safety.py) on two saved real reports, plus its budget and cache."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import json
from tests._t import run
from discord_bot.safety import SafetyClient, parse_report

DATA = pathlib.Path(__file__).resolve().parent / "data"
AMM = json.loads((DATA / "safety_report_amm.json").read_text(encoding="utf-8"))
CURVE = json.loads((DATA / "safety_report_curve.json").read_text(encoding="utf-8"))
T = 1_800_000_000.0


class Resp:
    def __init__(self, status=200, data=None):
        self.status_code, self._data = status, data

    def json(self):
        if self._data is None:
            raise ValueError("not json")
        return self._data


class Session:
    def __init__(self, answer):
        self.answer, self.calls = answer, 0

    def get(self, url, timeout=None, headers=None):
        self.calls += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


def test_pools_left_out_of_holders():
    s = parse_report(AMM)
    assert s["top1"] < 4 and s["top10"] < 30            # the 33% "holder" is the trading pool, not a person
    c = parse_report(CURVE)
    assert c["top1"] < 3 and c["on_curve"] is True and parse_report(AMM)["on_curve"] is False


def test_pool_size_for_liquidity_and_buy_size():
    s, c = parse_report(AMM), parse_report(CURVE)
    assert abs(s["pool_quote_usd"] - 4156.12) < 0.01 and abs(c["pool_quote_usd"] - 4249.23) < 0.01   # biggest pool
    assert abs(s["liq_usd"] - (4156.12 + 5386.11 + 0.26)) < 0.05 and abs(c["liq_usd"] - 8250.86) < 0.05
    assert parse_report(dict(AMM, totalMarketLiquidity=12038.78))["liq_usd"] == 12038.78   # the report's own total


def test_report_facts():
    s = parse_report(AMM)
    assert s["mint_off"] is True and s["freeze_off"] is True and s["lp_locked_pct"] == 100
    assert s["holders"] == AMM["totalHolders"] and s["linked"] == AMM["graphInsidersDetected"]
    assert abs(s["creator_pct"] - 0.744) < 0.01 and s["dangers"] == []
    risky = dict(AMM, mintAuthority="Mint111", freezeAuthority=None,
                 risks=[{"name": "Single holder ownership", "level": "danger"}, {"name": "Low liquidity", "level": "warn"}])
    r = parse_report(risky)
    assert r["mint_off"] is False and r["freeze_off"] is True and r["dangers"] == ["Single holder ownership"]


def test_garbage_reports():
    assert parse_report(None) is None and parse_report([]) is None and parse_report({"error": "x"}) is None
    thin = parse_report({"mint": "M", "mintAuthority": None, "freezeAuthority": None})
    assert thin["top10"] is None and thin["holders"] is None and thin["mint_off"] is True
    unknown = parse_report({"mint": "M"})                                     # keys missing: unknown, not "safe"
    assert unknown["mint_off"] is None and unknown["freeze_off"] is None
    odd = parse_report({"mint": "M", "markets": "x", "topHolders": [1, None, {"pct": "9"}], "knownAccounts": [],
                        "token": "y", "risks": [None, 3], "lp": 5})
    assert odd is None or odd["top10"] is None                                # never crashes


def test_client_budget_cache_and_failures():
    clock = Clock(100.0)
    ok = Session(Resp(200, AMM))
    c = SafetyClient(per_min=6, burst=1, session=ok, clock=clock)
    first, status = c.lookup("599h3tRUnep6PeQcEaUadosDyZk3uzs173f6h8NTpump", T)
    again, status2 = c.lookup("599h3tRUnep6PeQcEaUadosDyZk3uzs173f6h8NTpump", T + 60)
    assert status == status2 == "ok" and first == again and ok.calls == 1           # cached 10 minutes
    assert c.lookup("OtherMint", T)[1] == "busy" and ok.calls == 1                    # no budget: never waits
    for answer, want in ((Resp(404, {"error": "not found"}), "missing"), (Resp(500, None), "error"),
                         (ConnectionError("down"), "error"), (Resp(429, None), "busy")):
        cl = SafetyClient(session=Session(answer), clock=Clock(0.0))
        assert cl.lookup("M", T) == (None, want), answer


if __name__ == "__main__": run(globals())
