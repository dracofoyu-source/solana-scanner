"""Paper money test (spec §9): what a $50 buy at each alert would have made, at pump.fun's real fees and price slip.

Grading only -- nothing here trades. Pure functions. Pools are constant product with virtual reserves, so a pool's state
follows from its price alone: x = sqrt(price * k), y = sqrt(k / price). The curve numbers and the fee table are the ones
the practice-trader project checked against real trades on 15 Oct (practice-trader/practice/fees.py, pricing.py).
"""
import math
from bisect import bisect_right

FEES_CHECKED = "pump.fun/docs/fees dated 2026-10-08, read 2026-10-15 (copied from practice-trader/practice/fees.py)"
CURVE_FEE = 0.0125            # bonding curve: 0.30% creator + 0.95% protocol, on every buy and sell
# PumpSwap canonical SOL pools: (lower bound of market cap in SOL, inclusive; total fee)
PUMPSWAP_TIERS = [(0, 0.0125), (420, 0.012), (1470, 0.0115), (2460, 0.011), (3440, 0.0105), (4420, 0.010),
                  (9820, 0.0095), (14740, 0.009), (19650, 0.0085), (24560, 0.008), (29470, 0.0075), (34380, 0.007),
                  (39300, 0.0065), (44210, 0.006), (49120, 0.0055), (54030, 0.00525), (58940, 0.005), (63860, 0.00475),
                  (68770, 0.0045), (73681, 0.00425), (78590, 0.004), (83500, 0.00375), (88400, 0.0035), (93330, 0.00325),
                  (98240, 0.003)]
_BOUNDS = [b for b, _ in PUMPSWAP_TIERS]
NETWORK_SOL = 0.0002          # Solana base fee + small priority fee per transaction; no paid express lane
SUPPLY = 1e9                  # every pump.fun coin: market cap in SOL = price * 1e9
_K = {"c": 30.0 * 1_073_000_000.0,              # bonding curve at launch (virtual SOL, tokens)
      "a": 84.985 * 206_900_000.0}              # PumpSwap pool right after graduation


def trade_fee(kind, mcap_sol):
    if kind == "c":
        return CURVE_FEE
    if kind == "a":
        return PUMPSWAP_TIERS[max(bisect_right(_BOUNDS, mcap_sol) - 1, 0)][1]
    raise ValueError(f"unknown pool kind {kind!r}")


def pool_at(kind, price):
    k = _K[kind]
    return math.sqrt(price * k), math.sqrt(k / price)


def buy_tokens(kind, price, sol_spend):
    """Tokens for sol_spend in total; the fee is paid on top of what enters the pool."""
    net = sol_spend / (1 + trade_fee(kind, price * SUPPLY))
    x, y = pool_at(kind, price)
    return y * net / (x + net)


def sell_sol(kind, price, tokens):
    """SOL back for selling tokens into the pool at this price, after the fee."""
    x, y = pool_at(kind, price)
    gross = x * tokens / (y + tokens)
    return gross * (1 - trade_fee(kind, price * SUPPLY))


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def paper_trade(row, usd=50.0, fallback_sol_usd=None):
    """dict(pnl_usd, exit, cost_sol) for one alert: buy at T + 1 min, sell at exactly 10x entry if the coin ran,
    else at its 24 h price. No grade (assumed_no) or no 24 h price -> the whole $50 is lost (the cautious choice)."""
    sol_usd = _num(row.get("meta_sol_usd")) or _num(fallback_sol_usd)
    if not sol_usd:
        raise ValueError("no SOL price for the paper money test")
    cost = usd / sol_usd
    entry, p24 = _num(row.get("meta_entry_sol")), _num(row.get("meta_p24_x"))
    ran = row.get("label_status") in ("graded", "instant") and _num(row.get("runner")) == 1
    if row.get("label_status") not in ("graded", "instant") or not entry or entry <= 0 or (not ran and p24 is None):
        return {"pnl_usd": -usd, "exit": "total_loss", "cost_sol": cost}
    migrated = _num(row.get("meta_migrated_s"))
    t0 = 60 * float(row["moment"])
    kind = lambda secs: "a" if migrated is not None and migrated <= secs else "c"   # noqa: E731
    tokens = buy_tokens(kind(t0 + 60), entry, cost - NETWORK_SOL)
    mins = _num(row.get("mins_to_10x"))
    if ran:
        exit_, at, price = "10x", t0 + 60 * (mins if mins is not None else 1440), 10 * entry
    else:
        exit_, at, price = "24h", t0 + 86400, p24 * entry
    if price <= 0:
        return {"pnl_usd": -usd, "exit": "total_loss", "cost_sol": cost}
    back = sell_sol(kind(at), price, tokens) - NETWORK_SOL
    return {"pnl_usd": (back - cost) * sol_usd, "exit": exit_, "cost_sol": cost}
