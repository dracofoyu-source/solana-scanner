"""Safety facts for a coin from a free public token-safety report (one call per coin, own small budget, cached 10 min).
Its name is never shown in Discord (brand rule). The trading pools are left out of the holder figures: a pool holds
a big share of every coin and is not a person."""
import time

import requests

from discord_bot.limits import TtlCache
from tracker.limiter import TokenBucket

REPORT = "https://api.rugcheck.xyz/v1/tokens/{mint}/report"
CACHE_S = 600


def _num(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def parse_report(r):
    """The report -> {mint_off, freeze_off, lp_locked_pct, on_curve, top1, top10, holders, linked, creator_pct,
    dangers, liq_usd, pool_quote_usd}; None for anything that isn't a report. Missing parts stay None (shown as
    "n/a", earn no points) -- a missing authority is unknown, never "off"."""
    if not isinstance(r, dict) or "mint" not in r:
        return None
    try:
        return _parse(r)
    except (AttributeError, TypeError, ValueError, KeyError):
        return None                                     # an odd report counts as unavailable, never crashes a post


def _parse(r):
    markets = [m for m in r.get("markets") or [] if isinstance(m, dict)]
    known = r.get("knownAccounts") if isinstance(r.get("knownAccounts"), dict) else {}
    pools = {m.get("pubkey") for m in markets}

    def is_pool(h):
        owner = h.get("owner")
        return owner in pools or (known.get(owner) or {}).get("type") == "AMM" \
            or (known.get(h.get("address")) or {}).get("type") == "AMM"

    holders = [h for h in r.get("topHolders") or [] if isinstance(h, dict) and _num(h.get("pct")) is not None]
    people = sorted((h["pct"] for h in holders if not is_pool(h)), reverse=True)
    locked = [_num((m.get("lp") or {}).get("lpLockedPct")) for m in markets]
    locked = [x for x in locked if x is not None]
    supply = _num((r.get("token") or {}).get("supply"))
    creator = _num(r.get("creatorBalance"))
    sides = [((m.get("lp") or {}).get("quoteUSD"), (m.get("lp") or {}).get("baseUSD")) for m in markets]
    quotes = [_num(q) for q, _ in sides if _num(q)]
    # DexScreener often has no liquidity for launch-style pools; the report does. On the launch curve its pool sides
    # already include the curve's built-in reserves (both sides are worth about the same), which is what the price
    # moves against -- so the buy-size estimate can use the biggest pool's quote side as it is.
    liq = _num(r.get("totalMarketLiquidity")) or (sum((_num(q) or 0) + (_num(b) or 0) for q, b in sides) or None)
    return {"mint_off": r["mintAuthority"] is None if "mintAuthority" in r else None,
            "freeze_off": r["freezeAuthority"] is None if "freezeAuthority" in r else None,
            "lp_locked_pct": max(locked) if locked else None,
            "on_curve": bool(markets) and all(m.get("marketType") == "pump_fun" for m in markets),
            "top1": people[0] if people else None, "top10": sum(people[:10]) if people else None,
            "holders": int(r["totalHolders"]) if _num(r.get("totalHolders")) is not None else None,
            "linked": int(r["graphInsidersDetected"]) if _num(r.get("graphInsidersDetected")) is not None else None,
            "creator_pct": creator / supply * 100 if creator is not None and supply else None,
            "liq_usd": liq, "pool_quote_usd": max(quotes) if quotes else None,
            "dangers": [str(x.get("name")) for x in r.get("risks") or []
                        if isinstance(x, dict) and x.get("level") == "danger" and x.get("name")]}


class SafetyClient:
    def __init__(self, per_min=6, burst=2, session=None, clock=time.monotonic):
        self.bucket = TokenBucket(per_min, burst, clock=clock)
        self.session = session or requests.Session()
        self.cache = TtlCache(CACHE_S)

    def lookup(self, mint, now):
        """(facts, status): status ok / missing / busy (no budget) / error. Never waits."""
        cached = self.cache.get(mint, now)
        if cached is not None:
            return cached, "ok"
        if not self.bucket.try_take():
            return None, "busy"
        try:
            r = self.session.get(REPORT.format(mint=mint), timeout=10, headers={"Accept": "application/json"})
        except (requests.RequestException, OSError):
            return None, "error"
        if r.status_code == 429:
            self.bucket.block_for(60)
            return None, "busy"
        if r.status_code in (400, 404):
            return None, "missing"
        try:
            facts = parse_report(r.json()) if r.status_code == 200 else None
        except ValueError:
            facts = None
        if facts is None:
            return None, "error"
        self.cache.put(mint, facts, now)
        return facts, "ok"
