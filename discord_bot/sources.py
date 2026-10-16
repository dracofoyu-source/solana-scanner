"""Where the bot's facts come from: the tracker's local read-only API first, DexScreener for live market data (its own
small budget, separate from the tracker's), and the scan answer built from both."""
import time

import requests

from discord_bot import texts
from discord_bot.addresses import looks_like_coin
from tracker.limiter import TokenBucket
from tracker.snapshots import compact_pair

TRACKER = "http://127.0.0.1:8790"
DEX_TOKEN = "https://api.dexscreener.com/tokens/v1/solana/{mint}"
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


def is_known_coin(addr, tracker):
    """A pump.fun address, or one the tracker knows. An offline tracker counts as 'not known', so the guard still acts
    on pump addresses but never deletes a wallet address it can't check."""
    if looks_like_coin(addr):
        return True
    info = tracker.coin(addr)
    return bool(info and info.get("known") is True)


def scan_info(mint, tracker, dex, cache, now):
    cached = cache.get(mint, now)
    if cached is not None:
        return cached
    t = tracker.coin(mint)
    d, status = dex.lookup(mint)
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
    embed = texts.scan_reply(mint, t, d, notes, now)
    cache.put(mint, embed, now)
    return embed
