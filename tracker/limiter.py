"""Token bucket: at most `per_min` requests a minute (bursts up to `burst`), shared by every thread.

On-demand callers (try_take: they answer someone right now and can't queue) can be given their own small allowance
on top (`on_demand_per_min`, `on_demand_burst`). Then they only ever use that allowance and the waiting callers (the
background recorders) only ever use theirs, so neither can starve the other. A 429 pauses both.
"""
import threading
import time


class TokenBucket:
    def __init__(self, per_min, burst, clock=time.monotonic, sleep=time.sleep, on_demand_per_min=0, on_demand_burst=0):
        self.rate = per_min / 60.0
        self.burst = burst
        self.od_rate, self.od_burst = on_demand_per_min / 60.0, on_demand_burst
        self.clock, self.sleep = clock, sleep
        self.tokens, self.od_tokens = float(burst), float(on_demand_burst)
        self.last = clock()
        self.blocked_until = 0.0
        self.lock = threading.Lock()

    def _refill(self, now):
        dt = max(0.0, now - self.last)
        self.tokens = min(self.burst, self.tokens + dt * self.rate)
        self.od_tokens = min(self.od_burst, self.od_tokens + dt * self.od_rate)
        self.last = now

    def wait(self):
        """Block until a request may be sent, then use up one token."""
        while True:
            with self.lock:
                now = self.clock()
                if now < self.blocked_until:
                    delay = self.blocked_until - now
                else:
                    self._refill(now)
                    if self.tokens >= 1 - 1e-9:
                        self.tokens -= 1
                        return
                    delay = (1 - self.tokens) / self.rate
            self.sleep(delay)

    def try_take(self):
        """Take a token only if one is free right now (never sleeps) -- for on-demand calls that mustn't queue.
        With an on-demand allowance, only from that allowance (never a waiting caller's token)."""
        with self.lock:
            now = self.clock()
            if now < self.blocked_until:
                return False
            self._refill(now)
            if self.od_burst:
                if self.od_tokens >= 1 - 1e-9:
                    self.od_tokens -= 1
                    return True
                return False
            if self.tokens >= 1 - 1e-9:
                self.tokens -= 1
                return True
            return False

    def block_for(self, seconds):
        """After a 429: no requests for `seconds`; then exactly one waiting call may go at once (normally the retry of
        the refused one, as the server asked), and every call after it a full interval later. Bursts start again from
        empty and the on-demand allowance from zero. (Until 30 Oct the bucket restarted empty, so the retry waited a
        whole extra interval: at 20/min the candle lane fell into a steady 429-every-other-call loop.)"""
        with self.lock:
            self.blocked_until = max(self.blocked_until, self.clock() + seconds)
            self.tokens = min(float(self.burst), 1.0)
            self.od_tokens = 0.0
            self.last = self.blocked_until
