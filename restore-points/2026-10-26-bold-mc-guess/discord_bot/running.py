"""Which Running-now coins to post, and when: each coin at most once a day, posts at least 2 minutes apart, and a coin
that waited more than 15 minutes is dropped (old news on a fast coin misleads). Only posts Discord accepted are
remembered, so a crash before Discord takes a post means the coin is offered again next round -- never posted twice."""


class RunningQueue:
    def __init__(self, state, once_s=86400, gap_s=120, max_age_s=900):
        self.state, self.once_s, self.gap_s, self.max_age_s = state, once_s, gap_s, max_age_s
        self.q = []                                    # [(queued_at, coin)] oldest first
        self.last_post = state.last_posted()           # spacing holds across a restart

    def __len__(self):
        return len(self.q)

    def offer(self, coins, now):
        queued = {c["mint"] for _, c in self.q}
        for c in coins or []:
            m = c.get("mint")
            if m and m not in queued and not self.state.posted_since(m, now - self.once_s) \
                    and not self.state.skipped_since(m, now - self.once_s):   # left out for launch bundles: a day too
                self.q.append((now, c))
                queued.add(m)

    def next_due(self, now):
        self.q = [(t, c) for t, c in self.q if now - t <= self.max_age_s]
        if not self.q or (self.last_post is not None and now - self.last_post < self.gap_s):
            return None
        return self.q[0][1]

    def accepted(self, mint, now):
        self.state.mark_posted(mint, now)
        self.q = [(t, c) for t, c in self.q if c["mint"] != mint]
        self.last_post = now

    def drop(self, mint):
        """Take a coin off the queue without marking it posted (it no longer qualifies, or nobody has its price)."""
        self.q = [(t, c) for t, c in self.q if c["mint"] != mint]

    def rejected(self, mint, now):
        """Discord refused the post: keep the coin at the front so it is tried again (unless it goes stale)."""
        hit = [(t, c) for t, c in self.q if c["mint"] == mint]
        self.q = hit + [(t, c) for t, c in self.q if c["mint"] != mint]
