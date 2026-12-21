import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import math
from tests._t import run
from tracker.money import CURVE_FEE, buy_tokens, paper_trade, pool_at, trade_fee


def runner_row(**kw):
    row = {"label_status": "graded", "runner": 1, "moment": 2, "mins_to_10x": 30.0, "meta_entry_sol": 3e-8,
           "meta_p24_x": 4.0, "meta_migrated_s": float("nan"), "meta_sol_usd": 150.0}
    row.update(kw)
    return row


def test_curve_matches_real_trade():
    x, y = pool_at("c", 30 / 1.073e9)                            # a fresh curve: 30 virtual SOL, 1.073B tokens
    assert math.isclose(x, 30, rel_tol=1e-6) and math.isclose(y, 1.073e9, rel_tol=1e-6)
    t = buy_tokens("c", 30 / 1.073e9, 3 * (1 + CURVE_FEE))       # 3 SOL into the curve after the 1.25% fee
    assert abs(t - 97545454.545) < 0.01                          # what a real 3 SOL buy got (practice-trader check)


def test_fee_tiers():
    assert trade_fee("a", 419) == 0.0125 and trade_fee("a", 420) == 0.012 and trade_fee("a", 98240) == 0.003
    assert trade_fee("c", 10 ** 6) == CURVE_FEE


def test_runner_exits_at_10x():
    r = paper_trade(runner_row())
    assert r["exit"] == "10x" and 300 < r["pnl_usd"] < 450, r


def test_loser_exits_at_p24():
    r = paper_trade(runner_row(runner=0, mins_to_10x=float("nan"), meta_p24_x=0.5))
    assert r["exit"] == "24h" and -27 < r["pnl_usd"] < -24, r


def test_assumed_no_is_total_loss():
    r = paper_trade({"label_status": "assumed_no", "runner": 0, "moment": 2, "mins_to_10x": float("nan"),
                     "meta_entry_sol": float("nan"), "meta_p24_x": float("nan"), "meta_migrated_s": float("nan"),
                     "meta_sol_usd": 150.0})
    assert r["exit"] == "total_loss" and r["pnl_usd"] == -50.0
    r2 = paper_trade(runner_row(runner=0, mins_to_10x=float("nan"), meta_p24_x=float("nan")))
    assert r2["exit"] == "total_loss" and r2["pnl_usd"] == -50.0


def test_graduated_uses_pumpswap():
    curve, swap = paper_trade(runner_row()), paper_trade(runner_row(meta_migrated_s=0.0))
    assert swap["exit"] == "10x" and abs(swap["pnl_usd"] - curve["pnl_usd"]) > 1


def test_missing_sol_price_uses_fallback():
    a = paper_trade(runner_row(meta_sol_usd=float("nan")), fallback_sol_usd=150.0)
    assert math.isclose(a["pnl_usd"], paper_trade(runner_row())["pnl_usd"])


if __name__ == "__main__": run(globals())
