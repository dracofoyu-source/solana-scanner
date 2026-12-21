"""GET + JSON with the shared per-host limiter. Obeys 429 Retry-After; never crashes on HTML or network errors."""
import collections
from urllib.parse import urlsplit

import requests

MAX_TRIES = 3            # the first call + 2 retries after a 429


class Http:
    def __init__(self, buckets, session=None, log=print):
        self.buckets = buckets
        self.session = session or requests.Session()
        self.log = log
        self.stats = collections.defaultdict(lambda: {"calls": 0, "s429": 0, "errors": 0, "bad_json": 0})

    def get_json(self, url, params=None, timeout=20, max_tries=MAX_TRIES, wait=True):
        """Returns (status, data). status 0 = network error (or, with wait=False, no request budget free right now);
        data None when the body isn't JSON."""
        host = urlsplit(url).netloc
        bucket = self.buckets.get(host)
        st = self.stats[host]
        for _ in range(max_tries):
            if bucket:
                if wait:
                    bucket.wait()
                elif not bucket.try_take():
                    return 0, None
            st["calls"] += 1
            try:
                r = self.session.get(url, params=params, timeout=timeout)
            except requests.RequestException as e:
                st["errors"] += 1
                self.log(f"http error {host}: {type(e).__name__}: {str(e)[:120]}")
                return 0, None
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
                return r.status_code, None
            try:
                return 200, r.json()
            except ValueError:
                st["bad_json"] += 1
                return 200, None
        return 429, None
