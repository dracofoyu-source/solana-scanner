"""Token bucket: at most `per_min` requests a minute (bursts up to `burst`), shared by every thread."""
import threading
import time


class TokenBucket:
    def __init__(self, per_min, burst, clock=time.monotonic, sleep=time.sleep):
        self.rate = per_min / 60.0
        self.burst = burst
        self.clock, self.sleep = clock, sleep
        self.tokens = float(burst)
        self.last = clock()
        self.blocked_until = 0.0
        self.lock = threading.Lock()

    def wait(self):
        """Block until a request may be sent, then use up one token."""
        while True:
            with self.lock:
                now = self.clock()
                if now < self.blocked_until:
                    delay = self.blocked_until - now
                else:
                    self.tokens = min(self.burst, self.tokens + max(0.0, now - self.last) * self.rate)
                    self.last = now
                    if self.tokens >= 1 - 1e-9:
                        self.tokens -= 1
                        return
                    delay = (1 - self.tokens) / self.rate
            self.sleep(delay)

    def try_take(self):
        """Take a token only if one is free right now (never sleeps) -- for on-demand calls that mustn't queue."""
        with self.lock:
            now = self.clock()
            if now < self.blocked_until:
                return False
            self.tokens = min(self.burst, self.tokens + max(0.0, now - self.last) * self.rate)
            self.last = now
            if self.tokens >= 1 - 1e-9:
                self.tokens -= 1
                return True
            return False

    def block_for(self, seconds):
        """After a 429: no requests for `seconds`, then start again from an empty bucket."""
        with self.lock:
            self.blocked_until = max(self.blocked_until, self.clock() + seconds)
            self.tokens = 0.0
            self.last = self.blocked_until
