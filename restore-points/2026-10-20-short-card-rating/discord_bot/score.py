"""The screen score (owner, 16 Oct): simple published rules over today's public numbers -- not a forecast. Every rule
that earns points becomes a "why it's here" line, so a reader can check the score by hand. The weights are a first
guess (spec 2026-10-16-discord-cards-design.md §2); /stats shows how each band really did.
Also: plain risk flags and a buy-size estimate. Pure functions: no network, no Discord."""
import math

from discord_bot.bundles import HEAVY_PCT
from discord_bot.texts import clean_name, money, plural

STRONG, MIXED = 75, 50
LOOK = {"STRONG": ("\U0001f7e2", 0x2ECC71), "MIXED": ("\U0001f7e1", 0xF1C40F), "WEAK": ("\U0001f534", 0xE74C3C),
        "PARTIAL": ("⚪", 0x95A5A6)}
MAX_REASONS = 6


def _f(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _get(d, *path):
    for p in path:
        d = d.get(p) if isinstance(d, dict) else None
    return _f(d)


def _tier(value, steps):
    """steps: [(threshold, points)] from the highest threshold down; the first one reached wins."""
    if value is None:
        return 0
    return next((pts for limit, pts in steps if value >= limit), 0)


def market_numbers(d):
    """The numbers both the score and the card use, from one DexScreener pair."""
    buys, sells = _get(d, "tx", "m5", "buys"), _get(d, "tx", "m5", "sells")
    trades = buys + sells if buys is not None and sells is not None else None
    vol_m5, vol_h1 = _get(d, "vol", "m5"), _get(d, "vol", "h1")
    mc = _get(d, "mc") or _get(d, "fdv")
    liq = _get(d, "liq")
    return {"buys": buys, "sells": sells, "trades": trades,
            "buy_share": buys / trades * 100 if trades else None,
            "pace": vol_m5 * 12 / vol_h1 if vol_m5 is not None and vol_h1 else None,
            "mc": mc, "liq": liq, "liq_share": liq / mc * 100 if liq is not None and mc else None,
            "turnover": vol_h1 / mc * 100 if vol_h1 is not None and mc else None}


def score(d, safety):
    """-> {total, momentum, market, safety, label, emoji, color, reasons}. Without safety facts the label is PARTIAL
    and total is None: never a full-looking score from half the facts."""
    n = market_numbers(d or {})
    earned = []                                             # (points, reason)

    def add(points, reason):
        if points:
            earned.append((points, reason))
        return points

    momentum = add(_tier(n["buy_share"], [(60, 15), (55, 10), (50, 5)]),
                   f"Buy share 5m: {n['buy_share']:.1f}% ({n['buys']:.0f} buys / {n['sells']:.0f} sells)"
                   if n["buy_share"] is not None else "")   # one decimal: 59.9% must not read as the 60% tier
    momentum += add(_tier(n["pace"], [(2.0, 15), (1.3, 10), (1.0, 5)]),
                    f"Volume pace: 5 min = x{n['pace']:.1f} the 1-hour average" if n["pace"] else "")
    momentum += add(_tier(n["trades"], [(300, 10), (100, 6), (30, 3)]),
                    f"Active: {n['trades']:.0f} trades in 5 min" if n["trades"] else "")
    mc = n["mc"]
    market = add(_tier(n["liq_share"], [(25, 10), (15, 6), (8, 3)]),
                 f"Liquidity {n['liq_share']:.1f}% of market cap" if n["liq_share"] is not None else "")
    market += add(8 if mc and 20_000 <= mc <= 2_000_000 else 4 if mc and 10_000 <= mc < 20_000 else 0,
                  f"Market cap {money(mc)}")
    market += add(_tier(n["turnover"], [(50, 7), (20, 4)]),
                  f"1h volume is {n['turnover']:.0f}% of market cap" if n["turnover"] is not None else "")
    safe = None
    if safety:
        s, lp, top10, linked = safety, _f(safety.get("lp_locked_pct")), _f(safety.get("top10")), safety.get("linked")
        safe = add(8 if s.get("mint_off") else 0, "Mint authority off")
        safe += add(8 if s.get("freeze_off") else 0, "Freeze authority off")
        safe += add(6 if s.get("on_curve") or (lp is not None and lp >= 95) else 0,
                    "Still on the launch curve" if s.get("on_curve") else f"Liquidity locked/burned: {lp or 0:.0f}%")
        safe += add(_tier(-top10 if top10 is not None else None, [(-25, 8), (-40, 4)]),
                    f"Top-10 wallets hold {top10 or 0:.0f}% (pools left out)")
        safe += add(5 if linked == 0 else 2 if isinstance(linked, int) and linked <= 3 else 0,
                    "No linked-wallet flags" if linked == 0 else f"Only {plural(linked, 'linked-wallet flag')}")
    total = momentum + market + safe if safe is not None else None
    label = "PARTIAL" if total is None else "STRONG" if total >= STRONG else "MIXED" if total >= MIXED else "WEAK"
    reasons = [r for _, r in earned][:MAX_REASONS]          # momentum, then market, then safety -- like the example
    return {"total": total, "momentum": momentum, "market": market, "safety": safe, "label": label,
            "emoji": LOOK[label][0], "color": LOOK[label][1], "reasons": reasons}


def risk_flags(d, safety, facts, age_min, bundle=None):
    """Plain warnings; an empty list means none found by this screen (the card says that doesn't mean none exist)."""
    n, s, t, out = market_numbers(d or {}), safety or {}, facts or {}, []
    heavy = _f((bundle or {}).get("supply_pct"))
    if heavy is not None and heavy >= HEAVY_PCT:            # first: it's the strongest warning on the card
        out.append(f"Launch bundles bought {heavy:.0f}% of supply -- most such coins ended the day near zero")
    if age_min is not None and age_min < 10:
        out.append("Under 10 minutes old")
    if n["buys"] is not None and n["sells"] is not None and n["sells"] > n["buys"]:
        out.append("More sells than buys in the last 5 min")
    h1 = _get(d or {}, "chg", "h1")
    if h1 is not None and h1 > 300:
        out.append(f"Up {h1:.0f}% in 1 hour -- late to the move")
    if n["liq_share"] is not None and n["liq_share"] < 5:
        out.append(f"Thin liquidity: {n['liq_share']:.1f}% of market cap")
    top10, top1, creator = _f(s.get("top10")), _f(s.get("top1")), _f(s.get("creator_pct"))
    if top10 is not None and top10 > 40:
        out.append(f"Top-10 wallets hold {top10:.0f}% (pools left out)")
    if top1 is not None and top1 > 10:
        out.append(f"One wallet holds {top1:.1f}% (pools left out)")
    if creator is not None and creator > 5:
        out.append(f"Creator still holds {creator:.1f}%")
    if s.get("mint_off") is False:
        out.append("Mint authority is ON (more coins can be made)")
    if s.get("freeze_off") is False:
        out.append("Freeze authority is ON (wallets can be frozen)")
    if isinstance(s.get("linked"), int) and s["linked"] > 0:
        out.append(plural(s["linked"], "linked-wallet flag"))
    out += [f"Safety report: {clean_name(x, cap=60, fallback='danger flag')}" for x in s.get("dangers") or []]
    launches, same = t.get("creator_launches_24h"), t.get("same_name_1h")
    if isinstance(launches, int) and launches >= 5:
        out.append(f"Creator launched {launches} coins in 24 h")
    if isinstance(same, int) and same >= 3:
        out.append(f"{same} other coins used this name or ticker in the last hour (copycats)")
    return out


def buy_impact(d, usd=100, quote_usd=None):
    """About how much a buy of `usd` moves the price, in %: a constant-product pool whose quote side holds
    `quote_usd` dollars (from the safety report), else half of the pair's `liq`."""
    q = _f(quote_usd)
    if not q:
        liq = _get(d or {}, "liq")
        q = liq / 2 if liq and liq > 0 else None
    if not q or q <= 0:
        return None
    return ((1 + usd / q) ** 2 - 1) * 100
