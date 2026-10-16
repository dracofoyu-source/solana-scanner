import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import math
import random
from tests._t import run
from tracker.features import LAB_MOMENTS, clues

C0 = 1_000_000                      # the coin's launch time as the tracker heard it
CREATOR = 7
COIN = {"created": C0, "creator_wallet": CREATOR, "sol_amount": 1.0, "instant": 0, "migrated": None,
        "name": "Goose", "symbol": "GOOSE"}
CTX = {"bot_wallets": {9}, "proven_wallets": {3}, "creator_launches": 2, "creator_graduated": 1, "creator_runners": 0,
       "same_name_1h": 4, "same_name_6h": 9}


def t(sec, wallet, side, sol, tokens, price=1e-8):
    return (C0 + sec, wallet, side, sol, tokens, price, "c", (sec + 10) * 1000)


# seconds after launch: the creator's own launch buy is stamped 1 s before the tracker heard of the launch
TRADES = [
    t(-1, CREATOR, "b", 1.0, 1000, 1.0e-8),
    t(0, 1, "b", 2.0, 1500, 1.2e-8),            # sniper: in the first 2 s (seconds t0 and t0+1) of the first trade
    t(30, 2, "b", 3.0, 1800, 1.5e-8),
    t(60, 3, "b", 1.5, 800, 1.8e-8),            # wallet 3 = bought earlier runners ("proven")
    t(90, 9, "s", 0.5, 300, 1.6e-8),            # wallet 9 = busy bot wallet
    t(150, CREATOR, "s", 0.6, 400, 1.5e-8),     # creator sells some
    t(200, 4, "b", 4.0, 1900, 2.0e-8),
    t(400, 2, "s", 1.0, 500, 1.9e-8),           # after the 5-minute mark
]


def snap(sec, mc, m5=10, web=1, soc=("twitter",)):
    return {"ts": C0 + sec, "pairs": [{"dex": "pumpfun", "mc": mc, "fdv": mc, "liq": None,
                                       "tx": {"m5": {"buys": m5, "sells": 2}}, "vol": {"h1": 900.0},
                                       "chg": {"m5": 12.5}, "web": web, "soc": list(soc), "boost": None}]}


SNAPS = [snap(60, 4000), snap(180, 7000, m5=30), snap(600, 9000, m5=50, web=0, soc=())]


def test_counts_and_sol():
    c = clues(COIN, TRADES, SNAPS, CTX, 5)            # everything up to 300 s
    assert (c["n_trades"], c["n_buys"], c["n_sells"]) == (7, 5, 2)
    assert (c["n_buyers"], c["n_sellers"]) == (5, 2)
    assert math.isclose(c["sol_in"], 11.5) and math.isclose(c["sol_out"], 1.1) and math.isclose(c["net_sol"], 10.4)
    assert math.isclose(c["buy_share"], 5 / 7)
    assert math.isclose(c["price_x"], 2.0)
    assert c["has_trades"] == 1


def test_speed_thresholds():
    c = clues(COIN, TRADES, SNAPS, CTX, 5)
    assert c["secs_to_sol5"] == 31                    # net 6.0 at +30 s, measured from the first trade (-1 s)
    assert c["secs_to_sol10"] == 201                  # net 10.4 at +200 s
    assert c["secs_to_sol20"] is None and c["secs_to_sol40"] is None
    assert math.isclose(c["trades_per_sol"], 7 / 10.4)


def test_concentration():
    c = clues(COIN, TRADES, SNAPS, CTX, 5)
    # tokens held: creator 600, w1 1500, w2 1800, w3 800, w4 1900 (w9 sold more than it bought: ignored) = 6600
    assert math.isclose(c["top1_share"], 1900 / 6600)
    assert math.isclose(c["top5_share"], 1.0) and math.isclose(c["top10_share"], 1.0)


def test_creator_sold():
    c = clues(COIN, TRADES, SNAPS, CTX, 5)
    assert c["creator_sold"] == 1 and math.isclose(c["creator_sold_share"], 400 / 1000)
    assert c["creator_buy_sol"] == 1.0
    assert clues(COIN, TRADES, SNAPS, CTX, 2)["creator_sold"] == 0       # the sale came at 150 s


def test_snipers_bots_proven_context():
    c = clues(COIN, TRADES, SNAPS, CTX, 5)
    assert c["snipers_2s"] == 1 and math.isclose(c["sniper_sol_share"], 2.0 / 11.5)   # the creator isn't a sniper
    assert math.isclose(c["bot_trade_share"], 1 / 7)
    assert c["proven_buyers"] == 1
    assert (c["creator_launches"], c["creator_graduated"], c["creator_runners"]) == (2, 1, 0)
    assert (c["same_name_1h"], c["same_name_6h"]) == (4, 9)


def test_windows_last_1m_3m():
    c = clues(COIN, TRADES, SNAPS, CTX, 5)            # window ends at 300 s
    assert c["trades_last1m"] == 0 and c["net_sol_last1m"] == 0.0
    assert math.isclose(c["net_sol_last3m"], 3.4)     # 150 s creator sale (-0.6) + 200 s buy (+4.0)


def test_snapshot_latest_before_t():
    c5 = clues(COIN, TRADES, SNAPS, CTX, 5)
    assert (c5["mc_usd"], c5["m5_txns"], c5["socials"], c5["has_web"]) == (7000, 32, 1, 1)
    c10 = clues(COIN, TRADES, SNAPS, CTX, 10)
    assert (c10["mc_usd"], c10["m5_txns"], c10["socials"], c10["has_web"]) == (9000, 52, 0, 0)
    assert clues(COIN, TRADES, SNAPS, CTX, 2)["mc_usd"] == 4000
    assert c5["chg_m5"] == 12.5 and c5["h1_vol"] == 900.0 and c5["boosted"] == 0


def test_graduated_by_t_and_flags():
    coin = {**COIN, "migrated": C0 + 200, "instant": 0}
    assert clues(coin, TRADES, SNAPS, CTX, 2)["graduated_by_t"] == 0
    assert clues(coin, TRADES, SNAPS, CTX, 5)["graduated_by_t"] == 1
    assert clues({**COIN, "instant": 1}, TRADES, SNAPS, CTX, 5)["instant"] == 1


def test_no_trades_means_none_not_zero():
    c = clues(COIN, None, SNAPS, CTX, 5)              # trades never downloaded: unknown, not "nobody bought"
    for k in ("n_trades", "n_buyers", "net_sol", "secs_to_sol5", "top1_share", "creator_sold", "snipers_2s",
              "bot_trade_share", "proven_buyers", "price_x"):
        assert c[k] is None, k
    assert c["has_trades"] == 0 and c["mc_usd"] == 7000
    e = clues(COIN, [], SNAPS, CTX, 5)                # downloaded, but no trades by T: known zero
    assert e["n_trades"] == 0 and e["buy_share"] is None and e["has_trades"] == 0


def test_bad_values():
    bad = [t(1, 1, "b", float("nan"), 100, float("nan")), t(5, 2, "b", 1.0, 100, 0.0), t(9, 3, "s", None, None, None)]
    weird_snap = [{"ts": C0 + 30, "pairs": [{"dex": "pumpfun", "mc": float("nan"), "fdv": None, "tx": None,
                                             "vol": None, "chg": None, "web": None, "soc": None, "boost": None}]}]
    c = clues(COIN, bad, weird_snap, {}, 2)           # no crash; unknown values come out as None
    assert c["price_x"] is None and c["mc_usd"] is None and c["m5_txns"] is None
    assert c["n_trades"] == 3 and c["proven_buyers"] == 0 and c["creator_launches"] is None


def test_no_look_ahead():
    rng = random.Random(7)
    for _ in range(200):
        n = rng.randint(0, 60)
        trades = sorted(t(rng.randint(-2, 900), rng.randint(1, 15), rng.choice("bs"), rng.uniform(0, 3),
                          rng.uniform(1, 2000), rng.uniform(1e-9, 9e-8)) for _ in range(n))
        snaps = sorted((snap(rng.randint(30, 900), rng.uniform(2000, 90000), rng.randint(0, 99)) for _ in range(5)),
                       key=lambda s: s["ts"])
        coin = {**COIN, "migrated": C0 + rng.randint(0, 900) if rng.random() < 0.3 else None}
        for m in LAB_MOMENTS:
            end = C0 + 60 * m
            cut_t = [x for x in trades if x[0] <= end]
            cut_s = [x for x in snaps if x["ts"] <= end]
            assert clues(coin, trades, snaps, CTX, m) == clues(coin, cut_t, cut_s, CTX, m)


def test_odd_snapshot_values_become_none():
    odd = [{"ts": C0 + 30, "pairs": [{"dex": "pumpfun", "mc": -5, "fdv": None, "liq": -1, "vol": {"h1": -3},
                                       "chg": {"m5": -40}, "tx": {"m5": {"buys": "7", "sells": 1}}}]}]
    c = clues(COIN, None, odd, {}, 2)
    assert c["mc_usd"] is None and c["liq_usd"] is None and c["h1_vol"] is None
    assert c["chg_m5"] == -40 and c["m5_txns"] is None
    junk = [{"ts": C0 + 30, "pairs": [{"dex": "pumpfun", "mc": 100, "tx": "junk", "vol": [1], "chg": 5}]}]
    j = clues(COIN, None, junk, {}, 2)                # no crash on non-dict values
    assert j["m5_txns"] is None and j["h1_vol"] is None and j["chg_m5"] is None and j["mc_usd"] == 100


def test_sniper_window_is_two_seconds():
    tr = [t(0, 1, "b", 1.0, 100), t(1, 2, "b", 1.0, 100), t(2, 3, "b", 1.0, 100), t(30, 4, "b", 1.0, 100)]
    assert clues({**COIN, "creator_wallet": 99}, tr, [], {}, 2)["snipers_2s"] == 2     # seconds t0 and t0+1 only


def test_has_image():
    def img(v):
        pair = {"dex": "pumpfun", "mc": 100}
        if v is not None:
            pair["img"] = v
        return clues(COIN, None, [{"ts": C0 + 30, "pairs": [pair]}], {}, 2)["has_image"]
    assert img(True) == 1 and img(False) == 0 and img(None) is None


if __name__ == "__main__": run(globals())
