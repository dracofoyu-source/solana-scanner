"""GET + JSON with the shared per-host limiter. Obeys 429 Retry-After; never crashes on HTML or network errors.

Since 22 Oct 2026 ~19:42 UTC pump.fun's edge (Cloudflare) answers requests without a browser User-Agent with a 403
"Just a moment..." page, so the tracker's own sessions send one (the same string as xfeed.py). Every other non-200
answer is counted per status code (s403, s404, ...) in the host's stats -- they show in the status line -- and logged at
most once per host and code every 10 minutes, so a block like that one can't go unseen again.

Since 2 Nov 2026 15:55 UTC pump.fun's edge shows the SERVER's IP a Cloudflare challenge (403, `cf-mitigated: challenge`,
"Just a moment...") even with the browser User-Agent; the same request from a home connection gets 200
(research/tracker-403-2026-11-02.md). A challenge says nothing about the coin, only about the moment, so get_json
answers it like a network error (status 0): the grader's "passing" failures then keep retrying a grade until
GRADE_RETRY_CAP_H instead of giving it up. After CHALLENGE_TRIP challenges in a row a lane makes no calls (status 0, no
request) and sends ONE test call every CHALLENGE_PAUSE_S; the first 200 resumes it (owner 3 Nov: "Back off + check
another source"). Nothing here tries to get past the challenge."""
import collections
import threading
import time
from urllib.parse import urlsplit

import requests

MAX_TRIES = 3            # the first call + 2 retries after a 429
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36"
HEADERS = {"User-Agent": UA, "Accept": "application/json"}
STATUS_LOG_S = 600       # one log line per host and status code at most every 10 minutes
CHALLENGE_TRIP = 5       # Cloudflare challenges in a row before a lane pauses
CHALLENGE_PAUSE_S = 3600 # then one test call an hour (the first 200 resumes the lane)


def is_challenge(status, headers):
    """pump.fun's edge asking for a browser check (2 Nov 2026): a 403 with `cf-mitigated: challenge`."""
    return status == 403 and str((headers or {}).get("cf-mitigated", "")).strip().lower() == "challenge"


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
        self.challenge = {}                            # lane -> {"row": challenges in a row, "paused_until": clock}
        self._ch_lock = threading.Lock()

    def paused(self, lane):
        """True while a lane is paused after Cloudflare challenges (for the status line)."""
        ch = self.challenge.get(lane)
        return bool(ch and ch["paused_until"] and self.clock() < ch["paused_until"])

    def _gate(self, host, st):
        """None = call; 0 = paused, don't call. When a pause has run out, this caller is the hourly test call and the
        pause is pushed on at once, so other threads keep waiting meanwhile."""
        with self._ch_lock:
            ch = self.challenge.get(host)
            if not ch or not ch["paused_until"]:
                return None
            now = self.clock()
            if now < ch["paused_until"]:
                st["paused"] = st.get("paused", 0) + 1
                return 0
            ch["paused_until"] = now + CHALLENGE_PAUSE_S
            return None

    def _challenged(self, host, st):
        with self._ch_lock:
            ch = self.challenge.setdefault(host, {"row": 0, "paused_until": 0.0})
            ch["row"] += 1
            st["challenge"] = st.get("challenge", 0) + 1
            if ch["row"] >= CHALLENGE_TRIP and not ch["paused_until"]:
                ch["paused_until"] = self.clock() + CHALLENGE_PAUSE_S
                self.log(f"http {host}: Cloudflare challenge {ch['row']} times in a row -- no calls to it for "
                         f"{CHALLENGE_PAUSE_S // 60} min, then 1 test call every {CHALLENGE_PAUSE_S // 60} min")

    def _answered(self, host):
        with self._ch_lock:
            ch = self.challenge.get(host)
            if ch and (ch["row"] or ch["paused_until"]):
                if ch["paused_until"]:
                    self.log(f"http {host}: answers again -- calls resume")
                ch["row"], ch["paused_until"] = 0, 0.0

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
        if self._gate(host, st) == 0:
            self.last_headers = {}
            return 0, None                             # paused after Cloudflare challenges: no request sent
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
            if is_challenge(r.status_code, self.last_headers):
                self._odd_status(host, r.status_code)
                self._challenged(host, st)
                return 0, None                         # about the moment, not the coin: like a network error
            self._answered(host)                       # any other answer came from past the edge: resume
            if r.status_code != 200:
                self._odd_status(host, r.status_code)
                return r.status_code, None
            try:
                return 200, r.json()
            except ValueError:
                st["bad_json"] += 1
                return 200, None
        return 429, None
