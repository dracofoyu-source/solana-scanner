"""GET + JSON with the shared per-host limiter. Obeys 429 Retry-After; never crashes on HTML or network errors.

Since 22 Oct 2026 ~19:42 UTC pump.fun's edge (Cloudflare) answers requests without a browser User-Agent with a 403
"Just a moment..." page, so the tracker's own sessions send one (the same string as xfeed.py). Every other non-200
answer is counted per status code (s403, s404, ...) in the host's stats -- they show in the status line -- and logged at
most once per host and code every 10 minutes, so a block like that one can't go unseen again."""
import collections
import time
from urllib.parse import urlsplit

import requests

MAX_TRIES = 3            # the first call + 2 retries after a 429
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36"
HEADERS = {"User-Agent": UA, "Accept": "application/json"}
STATUS_LOG_S = 600       # one log line per host and status code at most every 10 minutes


class Http:
    def __init__(self, buckets, session=None, log=print, clock=time.monotonic):
        self.buckets = buckets
        if session is None:                            # our own session: browser headers (a caller's is left as given)
            session = requests.Session()
            session.headers.update(HEADERS)
        self.session = session
        self.log, self.clock = log, clock
        self.stats = collections.defaultdict(lambda: {"calls": 0, "s429": 0, "errors": 0, "bad_json": 0})
        self.logged = {}                               # (host, status) -> when it was last logged
        self.last_headers = {}                         # the last answer's headers, lower-case names (e.g. x-degraded)

    def _odd_status(self, host, status):
        key = f"s{status}"
        self.stats[host][key] = self.stats[host].get(key, 0) + 1
        now = self.clock()
        last = self.logged.get((host, status))
        if last is None or now - last >= STATUS_LOG_S:
            self.logged[(host, status)] = now
            self.log(f"http {status} {host} (counted as {key}; logged at most every {STATUS_LOG_S // 60} min)")

    def lane(self, url):
        """A host can be split into lanes with their own budgets, keyed "<host>/<first path part>" (pump.fun's trades
        vs its candles, 30 Oct): the lane when it has a bucket, else the host. Stats are kept per lane too."""
        u = urlsplit(url)
        key = f"{u.netloc}/{u.path.lstrip('/').split('/', 1)[0]}"
        return key if key in self.buckets else u.netloc

    def get_json(self, url, params=None, timeout=20, max_tries=MAX_TRIES, wait=True):
        """Returns (status, data). status 0 = network error (or, with wait=False, no request budget free right now);
        data None when the body isn't JSON."""
        host = self.lane(url)
        bucket = self.buckets.get(host)
        st = self.stats[host]
        for _ in range(max_tries):
            if bucket:
                if wait:
                    bucket.wait()
                elif not bucket.try_take():
                    return 0, None
            st["calls"] += 1
            self.last_headers = {}
            try:
                r = self.session.get(url, params=params, timeout=timeout)
            except requests.RequestException as e:
                st["errors"] += 1
                self.log(f"http error {host}: {type(e).__name__}: {str(e)[:120]}")
                return 0, None
            self.last_headers = {str(k).lower(): v for k, v in (getattr(r, "headers", None) or {}).items()}
            if r.status_code == 429:
                st["s429"] += 1
                try:
                    wait = int(r.headers.get("Retry-After") or 60) + 2
                except ValueError:
                    wait = 62
                self.log(f"http 429 {host}: waiting {wait}s")
                if bucket:
                    bucket.block_for(wait)
                continue
            if r.status_code != 200:
                self._odd_status(host, r.status_code)
                return r.status_code, None
            try:
                return 200, r.json()
            except ValueError:
                st["bad_json"] += 1
                return 200, None
        return 429, None
