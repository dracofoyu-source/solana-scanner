"""Real Jupiter quotes (read-only GETs: no wallet, nothing signed). A quote's outAmount is what the swap would give now,
pool fees and price impact included. Three kinds of answer: an amount; NO_ROUTE = Jupiter says the coin can't be
traded (a 4xx with an errorCode, or an amount of 0); None = no answer (network, timeout, 5xx, 429, a bad body), which
never counts as "can't sell" (RULES.md 7.1). Shared budget: sliding windows, and a 429 blocks every call until
Jupiter's reset."""
import collections
import time

import requests

from callpaper.config import JUP_QUOTE, LAMPORTS, QUOTES_PER_10S, QUOTES_PER_MIN, SOL_MINT, USDC_MINT

NO_ROUTE = "no route"


class Limiter:
    """At most per_min quotes in any 60 s and per_10s in any 10 s (RULES.md 7.2)."""

    def __init__(self, per_min=QUOTES_PER_MIN, per_10s=QUOTES_PER_10S, clock=time.time):
        self.per_min, self.per_10s, self.clock = per_min, per_10s, clock
        self.recent, self.blocked_until = collections.deque(), 0.0

    def _trim(self, now):
        while self.recent and self.recent[0] <= now - 60:
            self.recent.popleft()

    def ready(self):
        now = self.clock()
        self._trim(now)
        if now < self.blocked_until or len(self.recent) >= self.per_min:
            return False
        return sum(1 for t in self.recent if t > now - 10) < self.per_10s

    def take(self):
        now = self.clock()
        self._trim(now)
        self.recent.append(now)

    def block_until(self, t):
        self.blocked_until = max(self.blocked_until, t)


class Jupiter:
    def __init__(self, session=None, limiter=None, clock=time.time, log=print):
        self.session = session or requests.Session()
        self.clock = clock
        self.limiter = limiter or Limiter(clock=clock)
        self.log = log

    def ready(self):
        return self.limiter.ready()

    def _quote(self, inp, out, amount):
        """outAmount as an int, NO_ROUTE, or None (see the module note)."""
        self.limiter.take()
        params = {"inputMint": inp, "outputMint": out, "amount": int(amount), "slippageBps": 500}
        try:
            r = self.session.get(JUP_QUOTE, params=params, timeout=10)
        except requests.RequestException as e:
            self.log(f"jupiter: {type(e).__name__}")
            return None
        if r.status_code == 429:
            try:
                until = float(r.headers.get("x-ratelimit-reset"))
            except (TypeError, ValueError):
                until = self.clock() + 10
            self.limiter.block_until(min(until, self.clock() + 60))
            self.log("jupiter: 429, waiting for the reset")
            return None
        if 400 <= r.status_code < 500:
            try:
                code = r.json().get("errorCode")
            except (ValueError, AttributeError):
                code = None
            return NO_ROUTE if code else None
        if r.status_code != 200:
            return None
        try:
            v = int(r.json()["outAmount"])
        except (ValueError, KeyError, TypeError):
            return None
        return v if v > 0 else NO_ROUTE

    def buy(self, mint, lamports):
        return self._quote(SOL_MINT, mint, lamports)

    def sell(self, mint, tokens):
        return self._quote(mint, SOL_MINT, tokens)

    def sol_usd(self):
        v = self._quote(SOL_MINT, USDC_MINT, LAMPORTS)
        return v / 1e6 if isinstance(v, int) else None
