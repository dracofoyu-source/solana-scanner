"""The screen score, its reasons, the risk flags and the buy-size estimate (discord_bot/score.py) -- every rule at its
edges, so the published rules and the code can't drift apart."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from tests._t import run
from discord_bot.score import buy_impact, risk_flags, score


def dex(buys=282, sells=189, vol_m5=19700, vol_h1=106200, liq=17800, mc=47200, chg_h1=1, dex_id="pumpswap"):
    return {"px": "0.00004724", "mc": mc, "fdv": mc, "liq": liq, "dex": dex_id,
            "tx": {"m5": {"buys": buys, "sells": sells}, "h1": {"buys": 1263, "sells": 894}},
            "vol": {"m5": vol_m5, "h1": vol_h1, "h24": vol_h1}, "chg": {"m5": -24, "h1": chg_h1, "h24": 1}}


SAFE = {"mint_off": True, "freeze_off": True, "lp_locked_pct": 100, "on_curve": False, "top1": 3.2, "top10": 21.0,
        "holders": 1030, "linked": 0, "creator_pct": 0.0, "dangers": []}


def test_friends_example_scores_strong():
    s = score(dex(), SAFE)
    # momentum: 282/471 = 59.9% buys -> 10 (the friend's card rounds it to "60%" and also shows 35/40),
    # pace 19.7K*12/106.2K = 2.2 -> 15, 471 trades -> 10 = 35
    # market: liq 37.7% 10, MC $47.2K 8, 1h vol 225% of MC 7 = 25; safety 8+8+6+8+5 = 35
    assert (s["momentum"], s["market"], s["safety"], s["total"]) == (35, 25, 35, 95)
    assert s["label"] == "STRONG" and len(s["reasons"]) <= 6
    assert any(r.startswith("Buy share 5m: 59.9% (282 buys / 189 sells)") for r in s["reasons"]), s["reasons"]
    assert any(r.startswith("Volume pace: 5 min = x2.2 the 1-hour average") for r in s["reasons"]), s["reasons"]
    unknown = score(dex(), dict(SAFE, mint_off=None, freeze_off=None))      # unknown is not "off"
    assert unknown["safety"] == 19


def test_momentum_edges():
    def m(**kw):
        return score(dex(**kw), SAFE)["momentum"]
    assert m(buys=60, sells=40, vol_m5=0, vol_h1=1000) == 15 + 0 + 6          # 60% buys, pace 0, 100 trades
    assert m(buys=59, sells=41, vol_m5=0, vol_h1=1000) == 10 + 0 + 6          # 59%
    assert m(buys=50, sells=50, vol_m5=0, vol_h1=1000) == 5 + 0 + 6           # exactly half
    assert m(buys=49, sells=51, vol_m5=0, vol_h1=1000) == 0 + 0 + 6
    assert m(buys=15, sells=14, vol_m5=0, vol_h1=1000) == 5 + 0 + 0           # 29 trades: none for activity
    assert m(buys=0, sells=0, vol_m5=1300, vol_h1=12000) == 0 + 10 + 0        # pace 1.3, no trades
    assert m(buys=0, sells=0, vol_m5=1000, vol_h1=12000) == 5                 # pace exactly 1.0
    assert m(buys=0, sells=0, vol_m5=999, vol_h1=12000) == 0
    assert m(buys=0, sells=0, vol_m5=1000, vol_h1=0) == 0                     # no 1h volume: no pace


def test_market_and_safety_edges():
    def mk(**kw):
        return score(dex(**kw), SAFE)["market"]
    assert mk(liq=25000, mc=100000, vol_h1=50000) == 10 + 8 + 7
    assert mk(liq=24999, mc=100000, vol_h1=49999) == 6 + 8 + 4
    assert mk(liq=8000, mc=100000, vol_h1=20000) == 3 + 8 + 4
    assert mk(liq=7999, mc=100000, vol_h1=19999) == 0 + 8 + 0
    assert mk(liq=0, mc=15000, vol_h1=0) == 0 + 4 + 0 and mk(liq=0, mc=9999, vol_h1=0) == 0
    assert mk(liq=0, mc=2_000_001, vol_h1=0) == 0

    def sf(**kw):
        return score(dex(), dict(SAFE, **kw))["safety"]
    assert sf(mint_off=False) == 27 and sf(freeze_off=False) == 27
    assert sf(lp_locked_pct=94.9) == 29 and sf(lp_locked_pct=None, on_curve=True) == 35
    assert sf(top10=25.0) == 35 and sf(top10=40.0) == 31 and sf(top10=40.1) == 27 and sf(top10=None) == 27
    assert sf(linked=1) == 32 and sf(linked=3) == 32 and sf(linked=4) == 30 and sf(linked=None) == 30


def test_labels_and_partial():
    assert score(dex(buys=40, sells=60, vol_m5=0), SAFE)["label"] in ("MIXED", "WEAK")
    weak = score(dex(buys=1, sells=9, vol_m5=0, liq=0, mc=5000, vol_h1=0), dict(SAFE, mint_off=False, freeze_off=False,
                                                                                 top10=80, linked=9))
    assert weak["label"] == "WEAK" and weak["total"] < 50
    mixed = score(dex(buys=55, sells=45, vol_m5=0, vol_h1=1000, liq=0), SAFE)
    assert 50 <= mixed["total"] < 75 and mixed["label"] == "MIXED"
    p = score(dex(), None)                                                      # no safety data: never a full score
    assert p["label"] == "PARTIAL" and p["total"] is None and p["safety"] is None and p["momentum"] == 35
    empty = score({}, None)
    assert empty["momentum"] == 0 and empty["market"] == 0 and empty["reasons"] == []


def test_risk_flags():
    calm = risk_flags(dex(), SAFE, {"seen": True, "creator_launches_24h": 1, "same_name_1h": 0}, age_min=15)
    assert calm == []
    bad = risk_flags(dex(buys=10, sells=40, chg_h1=450, liq=1000, mc=50000),
                     dict(SAFE, mint_off=False, freeze_off=False, top1=12.5, top10=55, creator_pct=8.0, linked=3,
                          dangers=["Single holder ownership"]),
                     {"seen": True, "creator_launches_24h": 7, "same_name_1h": 4}, age_min=6)
    text = " | ".join(bad)
    for want in ("Under 10 minutes old", "More sells than buys", "Up 450% in 1 hour", "Thin liquidity: 2.0%",
                 "Top-10 wallets hold 55%", "One wallet holds 12.5%", "Creator still holds 8.0%",
                 "Mint authority is ON", "Freeze authority is ON", "3 linked-wallet flags",
                 "Single holder ownership", "Creator launched 7 coins in 24 h", "4 other coins used this name"):
        assert want in text, (want, bad)
    assert risk_flags({}, None, None, age_min=None) == []
    evil = risk_flags(dex(), dict(SAFE, dangers=["Visit http://scam.xyz now"]), None, age_min=30)
    assert not any("http" in f.lower() for f in evil)                         # outside text can't carry a link


def test_buy_impact():
    assert abs(buy_impact({"liq": 20000}, 100) - 2.01) < 0.01                 # pool side $10K: (1.01)^2 - 1
    assert buy_impact({"liq": 0}, 100) is None and buy_impact({}, 100) is None


if __name__ == "__main__": run(globals())
