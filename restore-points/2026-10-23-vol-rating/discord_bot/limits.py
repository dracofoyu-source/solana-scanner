"""Small rate limits for the bot: n uses per key per window, and a short-lived answer cache."""
import collections


class PerKeyLimit:
    def __init__(self, n, window_s):
        self.n, self.window_s = n, window_s
        self.seen = collections.defaultdict(collections.deque)

    def allow(self, key, now):
        q = self.seen[key]
        while q and now - q[0] >= self.window_s:
            q.popleft()
        if len(q) >= self.n:
            return False
        q.append(now)
        return True


class TtlCache:
    def __init__(self, ttl_s):
        self.ttl_s, self.items = ttl_s, {}

    def get(self, key, now):
        hit = self.items.get(key)
        if hit is None or now - hit[1] > self.ttl_s:
            return None
        return hit[0]

    def put(self, key, value, now):
        if len(self.items) > 5000:                     # keep memory flat on a busy day
            self.items = {k: v for k, v in self.items.items() if now - v[1] <= self.ttl_s}
        self.items[key] = (value, now)
