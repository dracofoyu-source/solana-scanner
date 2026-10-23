"""Real Jupiter quotes (read-only GETs: no wallet, nothing signed). A quote's outAmount is what the swap would give now,
pool fees and price impact included. Shared budget: a token bucket, and a 429 blocks every call until Jupiter's reset."""
import time

import requests

from callpaper.config import JUP_QUOTE, LAMPORTS, QUOTE_BURST, QUOTES_PER_MIN, SOL_MINT, USDC_MINT


class Limiter:
    def __init__(self, per_min=QUOTES_PER_MIN, burst=QUOTE_BURST, clock=time.time):
        self.rate, self.burst, self.clock = per_min / 60.0, burst, clock
        self.tokens, self.at, self.blocked_until = float(burst), clock(), 0.0

    def _refill(self):
        now = self.clock()
        self.tokens = min(self.burst, self.tokens + (now - self.at) * self.rate)
        self.at = now

    def ready(self):
        self._refill()
        return self.tokens >= 1 and self.clock() >= self.blocked_until

    def take(self):
        self._refill()
        self.tokens -= 1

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
        """outAmount as an int, or None (no route, an error, a 429, a bad answer)."""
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
        if r.status_code != 200:
            return None
        try:
            v = int(r.json()["outAmount"])
        except (ValueError, KeyError, TypeError):
            return None
        return v if v > 0 else None

    def buy(self, mint, lamports):
        return self._quote(SOL_MINT, mint, lamports)

    def sell(self, mint, tokens):
        return self._quote(mint, SOL_MINT, tokens)

    def sol_usd(self):
        v = self._quote(SOL_MINT, USDC_MINT, LAMPORTS)
        return v / 1e6 if v else None
