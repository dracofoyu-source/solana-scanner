"""Launch bundles: how much of a coin's supply was bought in its first 3 blocks (the creation slot and the next two),
measured right before a post or scan (owner, 19 Oct: "some coins have VERY high bundle rate").

Since 29 Oct 2026 the trades come from pump.fun's website API (tracker.config.PUMP_TRADES; the old list answers 410):
`after=0-0-0-0` lists a coin's trades oldest first from its creation trade, however busy it has been since, and each
answer's cursor continues from there. The launch time and creator come from the tracker's database (read-only). Same
definitions as research/bundles/build_dataset.py: slot = the trade's block, s0 = the oldest trade's slot, buys with
slot - s0 <= 2, supply 1,000,000,000.

Its own budget (2 calls a minute, 3 s apart), separate from the tracker's. One call per lookup: a launch spread over
several pages is continued at the next lookup (status "busy" until then), so a lookup never waits. Launch bundles never
change, so a measured coin is remembered for good (memory + state.db).

Since 2 Nov 2026 15:55 UTC pump.fun's edge shows the server a Cloudflare challenge (research/tracker-403-2026-11-02.md).
After CHALLENGE_TRIP challenges in a row the client makes no calls and answers "unavailable" (the post round then posts
at once with "couldn't check" instead of waiting 3 rounds); one test call every CHALLENGE_PAUSE_S, and the first real
answer resumes it (owner 3 Nov: "Back off + check another source"). Nothing here tries to get past the challenge."""
import time

import requests

from tracker.config import PUMP_TRADES, SOL_QUOTES
from tracker.limiter import TokenBucket

SUPPLY = 1_000_000_000
LAUNCH_SLOTS = 2                  # slots s0, s0+1, s0+2: "the first 3 blocks"
MAX_PAGES = 5
FIRST = "0-0-0-0"                 # `after` this: the list starts at the coin's creation trade
TIMEOUT = (3, 6)                  # connect, read: one call can't hold the round (or a scan) for more than ~9 s
PARTIAL_KEEP_S = 900              # an unfinished multi-page measurement is forgotten after this
HEAVY_PCT = 50                    # risk flag on cards from here (the skip threshold itself is in core.py)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"


def slot_of(t):
    return int(t.get("blockId") or 0)


def _wallet(t):
    return (t.get("trader") or {}).get("address")


def _sol(t):
    if (t.get("quote") or {}).get("id") in SOL_QUOTES:
        q = t["quoteAmount"]
        return int(q["raw"]) / 10 ** int(q.get("decimals", 9))
    return float(t.get("valueNative") or 0)            # a curve priced in USDC & co: its SOL value


def _tokens(t):
    a = t["baseAmount"]
    return int(a["raw"]) / 10 ** int(a["decimals"])


def compute(trades, creator):
    """Website-API trades from the coin's first one onward (any order) -> the launch-bundle facts, or None without
    trades. A creator who made no launch buy simply isn't among the buyers."""
    if not trades:
        return None
    s0 = min(slot_of(t) for t in trades)
    buys = [t for t in trades if t.get("side") == "buy" and slot_of(t) - s0 <= LAUNCH_SLOTS]
    non = [t for t in buys if _wallet(t) != creator]
    sol = lambda ts: sum(_sol(t) for t in ts)
    tok = lambda ts: sum(_tokens(t) for t in ts)
    return {"wallets": len({_wallet(t) for t in buys}),
            "wallets_noncreator": len({_wallet(t) for t in non}),
            "sol": round(sol(buys), 3), "sol_noncreator": round(sol(non), 3),
            "supply_pct": round(tok(buys) / SUPPLY * 100, 2), "supply_pct_noncreator": round(tok(non) / SUPPLY * 100, 2),
            "launch_slot": s0}


def _page(status, d):
    """(swap trades, next_cursor or None) for a real page, else None (strict, like tracker/trades.py: an odd page is an
    error, never a quiet "no bundle")."""
    if status != 200 or not isinstance(d, dict) or not isinstance(d.get("trades"), list):
        return None
    if d.get("source") != "indexed" or "cursor" not in d:
        return None
    nxt = d["cursor"]
    if nxt is not None and not (isinstance(nxt, str) and nxt):
        return None
    if nxt is not None and not d["trades"]:
        return None
    swaps = []
    for t in d["trades"]:
        if not isinstance(t, dict):
            return None
        if t.get("kind", "swap") != "swap":
            continue
        try:
            ok = slot_of(t) > 0 and int(t["blockTimeMs"]) > 0 and t["side"] in ("buy", "sell") and _wallet(t) \
                and _sol(t) >= 0 and _tokens(t) >= 0
        except (KeyError, TypeError, ValueError, AttributeError):
            return None
        if not ok:
            return None
        swaps.append(t)
    return swaps, nxt


CHALLENGE_TRIP = 5                # Cloudflare challenges in a row before the client pauses
CHALLENGE_PAUSE_S = 3600          # then one test call an hour


def is_challenge(r):
    headers = {str(k).lower(): v for k, v in (getattr(r, "headers", None) or {}).items()}
    return r.status_code == 403 and str(headers.get("cf-mitigated", "")).strip().lower() == "challenge"


class BundleClient:
    def __init__(self, trackerdb, state=None, per_min=2, burst=2, min_gap_s=3, session=None, clock=time.monotonic):
        self.trackerdb, self.state = trackerdb, state
        self.bucket = TokenBucket(per_min, burst, clock=clock)
        self.min_gap_s, self.clock = min_gap_s, clock
        self.session = session or requests.Session()
        self.last_call = None
        self.known = {}                                 # mint -> facts (ok results, for good)
        self.partial = {}                               # mint -> unfinished multi-page measurement
        self.challenges, self.paused_until = 0, 0.0     # Cloudflare challenges in a row; no calls until then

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
        tracker never saw this coin launch) / unavailable (paused after Cloudflare challenges: don't wait for it). Never waits, never raises: an odd answer anywhere is "error", so a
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
            _created, creator = launch
            first_buy = getattr(self.trackerdb, "initial_buy", None)
            p = {"cursor": None, "trades": [], "pages": 0, "creator": creator, "started": now,
                 "initial_buy": first_buy(mint) if first_buy else None}
        if self.paused_until:
            if self.clock() < self.paused_until:
                return None, "unavailable"             # paused after Cloudflare challenges: no call
            self.paused_until = self.clock() + CHALLENGE_PAUSE_S   # this lookup is the hourly test call
        if not self._may_call():
            return None, "busy"
        params = {"limit": 100, "after": FIRST} if p["cursor"] is None else {"limit": 100, "cursor": p["cursor"]}
        try:
            r = self.session.get(PUMP_TRADES.format(mint=mint), timeout=TIMEOUT, params=params,
                                 headers={"User-Agent": UA, "Accept": "application/json"})
        except (requests.RequestException, OSError):
            return None, "error"
        if is_challenge(r):
            self.challenges += 1
            if self.challenges >= CHALLENGE_TRIP and not self.paused_until:
                self.paused_until = self.clock() + CHALLENGE_PAUSE_S
            self.partial.pop(mint, None)
            return None, ("unavailable" if self.paused_until else "error")
        self.challenges, self.paused_until = 0, 0.0     # a real answer from past the edge: resume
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
        page, nxt = got
        p["trades"] += page
        p["pages"] += 1
        s0 = min((slot_of(t) for t in p["trades"]), default=None)
        past_launch = s0 is not None and max((slot_of(t) for t in page), default=0) > s0 + LAUNCH_SLOTS
        if nxt is not None and not past_launch:
            if p["pages"] >= MAX_PAGES:
                self.partial.pop(mint, None)            # a launch window this busy isn't read any further
                return None, "error"
            p["cursor"] = nxt
            self.partial[mint] = p
            return None, "busy"                         # the next page at the next lookup
        self.partial.pop(mint, None)
        if not p["trades"]:
            return None, "error"                        # no trade at all: an answer to distrust
        ib = p.get("initial_buy")
        if ib and ib > 0 and not any(t.get("side") == "buy" and abs(_tokens(t) - ib) <= 1e-6 * ib for t in p["trades"]):
            return None, "error"                        # the list lacks the creation block (29 Oct: ~15% of coins):
                                                        # no facts rather than a launch measured from the wrong block
        facts = compute(p["trades"], p["creator"])
        self.known[mint] = facts
        if self.state is not None:
            try:
                self.state.put_bundle(mint, facts, now)
            except Exception:                           # not remembered across a restart this time; still a result
                pass
        return facts, "ok"
