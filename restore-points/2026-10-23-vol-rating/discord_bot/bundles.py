"""Launch bundles: how much of a coin's supply was bought in its first 3 blocks (the creation slot and the next two),
measured right before a post or scan (owner, 19 Oct: "some coins have VERY high bundle rate").

pump.fun's trade list is newest-first, but its cursor "<slotIndexId>-<timestamp ms>" means "trades older than this".
A cursor with slot zero and a time a few seconds after launch returns the coin's FIRST trades in one call, however busy
the coin has been since (research/bundles/calltime/NOTES.md). The launch time and creator come from the tracker's
database (read-only). Same definitions as research/bundles/build_dataset.py, checked equal on 5 coins: slot = first 18
digits of slotIndexId // 1e6, s0 = the oldest trade's slot, buys with slot - s0 <= 2, supply 1,000,000,000.

Its own budget (2 calls a minute, 3 s apart), separate from the tracker's. One call per lookup: a launch spread over
several pages is continued at the next lookup (status "busy" until then), so a lookup never waits. Launch bundles never
change, so a measured coin is remembered for good (memory + state.db)."""
import time

import requests

from tracker.config import PUMP_TRADES
from tracker.limiter import TokenBucket

SUPPLY = 1_000_000_000
LAUNCH_SLOTS = 2                  # slots s0, s0+1, s0+2: "the first 3 blocks"
WINDOW_S = 5                      # cursor this long after the tracker's launch time (first trades are ~1 s before it)
COVER_S = 2                       # the window must reach this far past the first trade (3 slots are ~1.2 s)
MAX_PAGES = 5
TIMEOUT = (3, 6)                  # connect, read: one call can't hold the round (or a scan) for more than ~9 s
PARTIAL_KEEP_S = 900              # an unfinished multi-page measurement is forgotten after this
HEAVY_PCT = 50                    # risk flag on cards from here (the skip threshold itself is in core.py)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"


def slot_of(t):
    return int(str(t.get("slotIndexId") or "0")[:18]) // 10**6


def cursor_for(ts):
    """The pump.fun cursor meaning "trades older than ts" (seconds)."""
    return "0" * 22 + "-" + str(int(ts * 1000))


def _ts(iso):
    from datetime import datetime
    return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()


def compute(trades, creator):
    """Trades from the coin's first one onward (any order) -> the launch-bundle facts, or None without trades.
    A creator who made no launch buy simply isn't among the buyers."""
    if not trades:
        return None
    s0 = min(slot_of(t) for t in trades)
    buys = [t for t in trades if t.get("type") == "buy" and slot_of(t) - s0 <= LAUNCH_SLOTS]
    non = [t for t in buys if t.get("userAddress") != creator]
    sol = lambda ts: sum(float(t.get("amountSol") or 0) for t in ts)
    tok = lambda ts: sum(float(t.get("baseAmount") or 0) for t in ts)
    return {"wallets": len({t.get("userAddress") for t in buys}),
            "wallets_noncreator": len({t.get("userAddress") for t in non}),
            "sol": round(sol(buys), 3), "sol_noncreator": round(sol(non), 3),
            "supply_pct": round(tok(buys) / SUPPLY * 100, 2), "supply_pct_noncreator": round(tok(non) / SUPPLY * 100, 2),
            "launch_slot": s0}


def _page(status, d):
    """(trades, has_more, next_cursor) for a real page, else None (strict, like tracker/trades.py: an odd page is an
    error, never a quiet "no bundle")."""
    if status != 200 or not isinstance(d, dict) or not isinstance(d.get("trades"), list):
        return None
    pg = d.get("pagination")
    if not isinstance(pg, dict) or not isinstance(pg.get("hasMore"), bool):
        return None
    for t in d["trades"]:
        if not isinstance(t, dict) or slot_of(t) <= 0 or not t.get("timestamp"):
            return None
    if pg["hasMore"] and not pg.get("nextCursor"):
        return None
    return d["trades"], pg["hasMore"], pg.get("nextCursor")


class BundleClient:
    def __init__(self, trackerdb, state=None, per_min=2, burst=2, min_gap_s=3, session=None, clock=time.monotonic):
        self.trackerdb, self.state = trackerdb, state
        self.bucket = TokenBucket(per_min, burst, clock=clock)
        self.min_gap_s, self.clock = min_gap_s, clock
        self.session = session or requests.Session()
        self.last_call = None
        self.known = {}                                 # mint -> facts (ok results, for good)
        self.partial = {}                               # mint -> unfinished multi-page measurement

    def _may_call(self):
        now = self.clock()
        if self.last_call is not None and now - self.last_call < self.min_gap_s:
            return False
        if not self.bucket.try_take():
            return False
        self.last_call = now
        return True

    def cached(self, mint):
        f = self.known.get(mint)
        if f is None and self.state is not None:
            try:
                f = self.state.get_bundle(mint)
            except Exception:                           # state.db unreadable right now: just not cached
                f = None
            if f is not None:
                self.known[mint] = f
        return f

    def lookup(self, mint, now):
        """(facts, status): ok / busy (no budget, or a multi-page launch still being read) / error / unknown (the
        tracker never saw this coin launch). Never waits, never raises: an odd answer anywhere is "error", so a
        post round or a scan can't be broken by it."""
        try:
            return self._lookup(mint, now)
        except Exception:
            self.partial.pop(mint, None)
            return None, "error"

    def _lookup(self, mint, now):
        f = self.cached(mint)
        if f is not None:
            return f, "ok"
        self.partial = {m: p for m, p in self.partial.items() if now - p["started"] <= PARTIAL_KEEP_S}
        p = self.partial.get(mint)
        if p is None:
            launch = self.trackerdb.launch(mint) if self.trackerdb else None
            if launch is None:
                return None, "error"                    # tracker database unreadable right now
            if launch is False:
                return None, "unknown"
            created, creator = launch
            p = {"cursor": cursor_for(created + WINDOW_S), "until": created + WINDOW_S, "trades": [], "pages": 0,
                 "creator": creator, "started": now, "widened": False}
        if not self._may_call():
            return None, "busy"
        try:
            r = self.session.get(PUMP_TRADES.format(mint=mint), timeout=TIMEOUT,
                                 params={"limit": 100, "cursor": p["cursor"], "minSolAmount": 0},
                                 headers={"User-Agent": UA, "Accept": "application/json"})
        except (requests.RequestException, OSError):
            return None, "error"
        if r.status_code == 429:
            self.bucket.block_for(60)
            return None, "busy"
        try:
            got = _page(r.status_code, r.json())
        except ValueError:
            got = None
        if got is None:
            self.partial.pop(mint, None)
            return None, "error"
        page, more, nxt = got
        p["trades"] += page
        p["pages"] += 1
        if more:
            if p["pages"] >= MAX_PAGES:
                self.partial.pop(mint, None)            # a launch window this busy isn't read any further
                return None, "error"
            p["cursor"] = nxt
            self.partial[mint] = p
            return None, "busy"                         # the next page at the next lookup
        self.partial.pop(mint, None)
        if not p["trades"]:
            return None, "error"                        # no trade before launch + a few s: launch time looks wrong
        first = min(_ts(t["timestamp"]) for t in p["trades"])
        if first + COVER_S > p["until"] and not p["widened"]:
            # the first trade came late against the tracker's launch time: read again with a later cursor
            self.partial[mint] = dict(p, cursor=cursor_for(first + WINDOW_S), until=first + WINDOW_S, trades=[],
                                      pages=0, widened=True)
            return None, "busy"
        facts = compute(p["trades"], p["creator"])
        self.known[mint] = facts
        if self.state is not None:
            try:
                self.state.put_bundle(mint, facts, now)
            except Exception:                           # not remembered across a restart this time; still a result
                pass
        return facts, "ok"
