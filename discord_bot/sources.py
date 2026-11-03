"""Where the bot's facts come from: the tracker's local read-only API first, DexScreener for live market data (its own
small budget, separate from the tracker's), and the scan answer built from both."""
import math
import time

import requests

from discord_bot import cards, texts
from discord_bot.addresses import looks_like_coin
from tracker.limiter import TokenBucket
from tracker.snapshots import compact_pair

TRACKER = "http://127.0.0.1:8790"
DEX_TOKEN = "https://api.dexscreener.com/tokens/v1/solana/{mint}"
DEX_TOKEN_PAIRS = "https://api.dexscreener.com/token-pairs/v1/solana/{mint}"   # every pair of one coin
DEX_PAIRS = "https://api.dexscreener.com/latest/dex/pairs/solana/{pairs}"      # up to 30 pairs by address
STUCK_LOOKUPS = 3                 # frozen-curve coins looked up one by one per prices() call
POOL_TTL_S = 1800                 # a coin's pool (or "none yet") is looked up again after this long
POOL_MIN_LIQ = 500                # dollars: thinner pools quote junk prices
OLD_PAIR_S = 3600


class TrackerClient:
    def __init__(self, base=TRACKER, session=None):
        self.base, self.session = base, session or requests.Session()

    def _get(self, path, headers=None):
        try:
            r = self.session.get(self.base + path, headers=headers or {}, timeout=5)
            data = r.json() if r.status_code == 200 else None
        except (requests.RequestException, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def running(self):
        """The tracker's Running-now list, or None when the tracker is offline or answers garbage."""
        data = self._get("/api/running", {"X-Runner-Tracker": "1"})
        coins = data.get("coins") if data else None
        return [c for c in coins if isinstance(c, dict) and c.get("mint")] if isinstance(coins, list) else None

    def coin(self, mint):
        data = self._get(f"/api/coin/{mint}")
        return data if data is not None and "known" in data else None


class DexClient:
    def __init__(self, per_min=10, burst=2, session=None, clock=time.monotonic):
        self.bucket = TokenBucket(per_min, burst, clock=clock)
        self.session = session or requests.Session()

    def lookup(self, mint):
        """(best pair compacted + name/symbol, status): status ok / missing / busy (no budget) / error. Never waits."""
        if not self.bucket.try_take():
            return None, "busy"
        try:
            r = self.session.get(DEX_TOKEN.format(mint=mint), timeout=10)
        except requests.RequestException:
            return None, "error"
        if r.status_code == 429:
            self.bucket.block_for(60)
            return None, "busy"
        try:
            pairs = r.json() if r.status_code == 200 else None
        except ValueError:
            return None, "error"
        if not isinstance(pairs, list):
            return None, "error"
        mine = [p for p in pairs if isinstance(p, dict) and (p.get("baseToken") or {}).get("address") == mint]
        if not mine:
            return None, "missing"
        best = max(mine, key=lambda p: ((p.get("volume") or {}).get("h1") or 0))
        base = best.get("baseToken") or {}
        return {**compact_pair(best), "name": base.get("name"), "symbol": base.get("symbol")}, "ok"

    def token(self, mint):
        return self.lookup(mint)[0]


def _pair_px(p):
    """(mint, price $, 1 h volume, liquidity $, dex, pair address) of one DexScreener pair, or None if it's odd."""
    if not isinstance(p, dict) or not isinstance(p.get("baseToken"), dict):
        return None
    try:
        px = float(p.get("priceUsd"))
        vol = float((p.get("volume") or {}).get("h1") or 0) if isinstance(p.get("volume"), dict) else 0.0
        liq = float((p.get("liquidity") or {}).get("usd") or 0) if isinstance(p.get("liquidity"), dict) else 0.0
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(px) and px > 0 and math.isfinite(vol) and math.isfinite(liq)):
        return None
    return p["baseToken"].get("address"), px, vol, liq, p.get("dexId"), p.get("pairAddress")


class PriceClient:
    """Batched prices for result tracking: up to 30 coins per DexScreener call, on its own small budget.

    Graduated coins (29 Oct, research/callouts/frozen_pair/REPORT.md): DexScreener's batch answer has one pair per coin,
    and for some graduated coins that is the dead launch-curve pair, frozen at the graduation price (~$42K MC), while
    the live pumpswap pool trades far lower. A curve pair is suspect when the tracker saw the coin graduate (at once:
    the dead pair keeps its last hour's volume for ~90 min) or when it has had no volume for an hour. A suspect coin's
    pool is looked up (token-pairs, a few coins a round, again every 30 min) and priced from it, all pools in one call.
    A graduated coin whose pool can't be priced this round is left out (it waits for the next round), never given the
    frozen price."""
    def __init__(self, per_min=6, burst=6, session=None, clock=time.monotonic):
        self.bucket = TokenBucket(per_min, burst, clock=clock)     # a full minute's calls in one round
        self.session = session or requests.Session()
        self.clock = clock
        self.pools = {}                                   # mint -> (live pool address or None, look again after)

    def _get(self, url):
        """Parsed JSON, or None (no budget, call failed, 429). Never waits."""
        if not self.bucket.try_take():
            return None
        try:
            r = self.session.get(url, timeout=10)
            data = r.json() if r.status_code == 200 else None
        except (requests.RequestException, ValueError):
            return None
        if r.status_code == 429:
            self.bucket.block_for(60)
            return None
        return data

    def prices(self, mints, graduated=()):
        """{mint: price in $} (coins without a price left out), or None when there's no budget or the call failed --
        then the round stops and those coins wait for the next one. Never waits. `graduated`: the mints the tracker saw
        graduate (see the class note)."""
        if len(mints) > 30:
            raise ValueError("at most 30 coins per call")
        if not mints:
            return {}
        pairs = self._get(DEX_TOKEN.format(mint=",".join(mints)))
        if not isinstance(pairs, list):
            return None
        best = {}
        for p in pairs:
            x = _pair_px(p)                               # odd answers are skipped, never crash the round
            if x and x[0] in mints and (x[0] not in best or x[2] > best[x[0]][2]):
                best[x[0]] = x
        out = {m: x[1] for m, x in best.items()}
        stuck = [m for m, x in best.items() if x[4] == "pumpfun" and (m in graduated or x[2] == 0)]
        if stuck:
            live = self._unstick(stuck)
            for m in stuck:
                if m in live:
                    out[m] = live[m]
                elif m in graduated:
                    out.pop(m)                            # never the frozen price: next round
        return out

    def _unstick(self, stuck):
        """{mint: live pool price} for suspect coins whose pool could be priced now."""
        now, out = self.clock(), {}
        for m in [m for m, (_, until) in self.pools.items() if now >= until + 86400]:
            del self.pools[m]                             # long gone from tracking
        due = [m for m in stuck if m not in self.pools or now >= self.pools[m][1]]
        for m in due[:STUCK_LOOKUPS]:
            got = self._get(DEX_TOKEN_PAIRS.format(mint=m))
            if not isinstance(got, list):
                break                                     # no budget / failed: try again next round
            live = [x for x in map(_pair_px, got)
                    if x and x[0] == m and x[4] != "pumpfun" and x[5] and x[3] >= POOL_MIN_LIQ]
            if live:                                      # pump.fun's own pool first, then the busiest, then the deepest
                x = max(live, key=lambda x: (x[4] == "pumpswap", x[2], x[3]))
                self.pools[m], out[m] = (x[5], now + POOL_TTL_S), x[1]
            else:
                self.pools[m] = (None, now + POOL_TTL_S)   # still on the curve (or no real pool yet)
        known = {self.pools[m][0]: m for m in stuck if m in self.pools and self.pools[m][0] and m not in out}
        if known:
            got = self._get(DEX_PAIRS.format(pairs=",".join(list(known)[:30])))
            pairs = got.get("pairs") if isinstance(got, dict) else None
            for x in map(_pair_px, pairs if isinstance(pairs, list) else []):
                if x and known.get(x[5]) == x[0]:
                    out[x[0]] = x[1]
        return out


def is_known_coin(addr, tracker):
    """A pump.fun address, or one the tracker knows. An offline tracker counts as 'not known', so the guard still acts
    on pump addresses but never deletes a wallet address it can't check."""
    if looks_like_coin(addr):
        return True
    info = tracker.coin(addr)
    return bool(info and info.get("known") is True)


def scan_info(mint, tracker, dex, cache, now, safety=None, trackerdb=None, bundles=None, tuned=None):
    cached = cache.get(mint, now)
    if cached is not None:
        return cached
    t = tracker.coin(mint)
    d, status = dex.lookup(mint)
    s, s_status = (safety.lookup(mint, now) if safety and d is not None   # no market at all: likely not a coin
                   else (None, "error"))
    # launch bundles share the posts' small budget; busy -> "couldn't check right now", never a wait
    b, b_status = (bundles.lookup(mint, now) if bundles is not None and d is not None
                   else (None, None if bundles is None else "error"))
    facts = trackerdb.facts(mint, now) if trackerdb else None
    notes = []
    if t is None:
        notes.append("the tracker is offline right now")
    if status in ("busy", "error"):
        notes.append("live price data busy, try again in a minute")
    known = bool(t and t.get("known"))
    if known and t.get("graduated_at"):
        notes.append("graduated")
    if known and d and not t.get("instant") and isinstance(d.get("pc"), (int, float)) \
            and d["pc"] / 1000 < (t.get("created") or 0) - OLD_PAIR_S:
        notes.append("old token, not a new launch")
    if not known and d is None and status == "missing" and t is not None:
        notes.append(texts.NOT_FOUND)
    embed, _ = cards.build("scan", mint, d, s, s_status, facts, now, notes=notes, tracker=t if known else None,
                           bundle=b, bundle_status=b_status, tuned=tuned)
    cache.put(mint, embed, now)
    return embed
