"""Records GMGN's X-tracker feed: tweets that mention a coin (owner 17 Oct: "integrate X calls into the coin tracker").

One request every XFEED_EVERY_S to GMGN's public feed (no sign-in) for the latest tweets that name a Solana coin; every
new one becomes a line in the "xcalls" day files (who tweeted, their followers and tags, the tweet's time and when the
tracker SAW it -- a live clue may only use what was seen by then -- the coin, and which earlier tweet a reply or quote
points at). Nothing is scored here: after the 24 Oct lab test these become clues ("called on X by N accounts by T").

Honest coverage: a page holds 20 tweets (~8 min of Solana tweets on 17 Oct). When the recorder may have missed some --
GMGN didn't answer, or a page came back with only new tweets -- the window goes into the tracker's gaps table (reason
"xfeed"), so the lab can tell "nobody tweeted" from "the recorder didn't look". A refusal (403/429) waits
XFEED_BACKOFF_S, other errors XFEED_RETRY_S, logged once per streak. After a restart it reads back today's and
yesterday's lines, so a tweet is saved once. Never trades; never stalls the rest of the recording.
"""
import collections
import threading
import time
from datetime import datetime, timezone

import requests

from tracker.config import XFEED_BACKOFF_S, XFEED_EVERY_S, XFEED_RETRY_S, XFEED_TW_TYPES, XFEED_URL, XFEED_USER_TAGS
from tracker.dataset import _files, _read

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/141.0 Safari/537.36",
           "Accept": "application/json", "Referer": "https://gmgn.ai/monitor?chain=sol"}
PARAMS = [("has_token", "true"), ("chain", "sol")] + [("user_tags", t) for t in XFEED_USER_TAGS] + \
         [("tw_types", t) for t in XFEED_TW_TYPES] + [("from_app", "gmgn"), ("os", "web"), ("app_lang", "en-US")]
SEEN_MAX = 5000                  # tweet ids remembered (a page has 20; ~300 coin tweets an hour)
TEXT_MAX = 500


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float("inf") else None


def _s(v):
    """Text as it can be written to a UTF-8 day file (a stray half-emoji would break the shared flush)."""
    return v.encode("utf-8", "replace").decode("utf-8") if isinstance(v, str) else v


def row_of(x, seen):
    """The saved line for one tweet that names a Solana coin, or None (another chain, or no coin address)."""
    tok = x.get("token") or {}
    if not isinstance(tok, dict) or tok.get("chain") != "sol" or not tok.get("ca"):
        return None
    user = x.get("user") or {}
    src = x.get("source_user") or {}
    quoted = x.get("quoted_user") or x.get("source_quoted_user") or {}
    ts = _num(x.get("tw_timestamp"))
    return {"mint": _s(tok["ca"]), "ts": ts / 1000 if ts else None, "seen": seen, "id": _s(x.get("id")),
            "tweet_id": _s(x.get("tweet_id")), "type": _s(x.get("tw_type")), "token_type": _s(x.get("tw_token_type")),
            "tags": [_s(t) for t in (x.get("user_tags") or [])], "user": _s(user.get("screen_name")),
            "user_id": _s(user.get("twitter_user_id")), "followers": _num(user.get("followers")),
            "verified": _s(user.get("verified_type")),
            # a reply / quote / repost: the tweet it points at (the coin may be named there, not in this one)
            "source_id": _s(x.get("source_id")), "source_user": _s(src.get("screen_name")),
            "source_followers": _num(src.get("followers")),
            "quoted_id": _s(x.get("quoted_tweet_id") or x.get("source_quoted_tweet_id")),
            "quoted_user": _s(quoted.get("screen_name")),
            "text": _s(((x.get("content") or {}).get("text") or "")[:TEXT_MAX]), "symbol": _s(tok.get("symbol")),
            "mcap": _num(tok.get("mcap")), "price": _num(tok.get("price"))}


class XFeed(threading.Thread):
    def __init__(self, store, session=None, log=print, clock=time.time, data_dir=None):
        super().__init__(daemon=True, name="xfeed")
        self.store, self.log, self.clock = store, log, clock
        self.session = session or requests.Session()
        self.session.headers.update(HEADERS)
        self.stats = {"polls": 0, "saved": 0, "other_chains": 0, "full_pages": 0, "errors": 0}
        self.seen = collections.OrderedDict()          # tweet ids, oldest first
        self.failing = 0                               # failed polls in a row (logged once per streak)
        self.last_ok = None                            # when GMGN last answered: a blind window starts there
        self.next_wait = XFEED_EVERY_S
        self.stop = threading.Event()
        if data_dir is not None:
            try:
                self.prime(data_dir, clock())
            except Exception as e:  # noqa: BLE001 -- a bad old file must never keep the tracker from starting
                log(f"xfeed: couldn't read back saved tweets ({type(e).__name__}); a few may be saved twice")

    def prime(self, data_dir, now):
        """Remember the tweets already saved today and yesterday (UTC), so a restart doesn't save them twice."""
        days = {datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d") for t in (now, now - 86400)}
        for p in _files(data_dir, "xcalls", days):
            for r in _read(p):
                if r.get("id"):
                    self._remember(r["id"])

    def _remember(self, tid):
        self.seen[tid] = None
        while len(self.seen) > SEEN_MAX:
            self.seen.popitem(last=False)

    def _fail(self, why, refused=False):
        self.stats["errors"] += 1
        self.failing += 1
        self.next_wait = XFEED_BACKOFF_S if refused else XFEED_RETRY_S
        if self.failing == 1:
            self.log(f"xfeed: GMGN didn't answer ({why}); trying again in {self.next_wait}s")
        return False

    def _gap(self, start, end):
        if start is not None and end is not None and end > start:
            self.store.add_gap(start, end, "xfeed")

    def step(self, now):
        """One poll. True when GMGN answered with a list of tweets, False otherwise."""
        first = self.stats["polls"] == 0
        self.stats["polls"] += 1
        try:
            r = self.session.get(XFEED_URL, params=PARAMS, timeout=15)
        except requests.RequestException as e:
            return self._fail(type(e).__name__)
        if r.status_code != 200:
            return self._fail(f"HTTP {r.status_code}", refused=r.status_code in (403, 429))
        try:
            data = r.json().get("data")
        except (ValueError, AttributeError):
            return self._fail("not JSON")
        if not isinstance(data, list):
            return self._fail("no tweet list")
        got = self.clock()                             # seen = when the answer arrived, never earlier
        new = [x for x in data if isinstance(x, dict) and x.get("id") and x["id"] not in self.seen]
        if self.failing:
            self.log(f"xfeed: GMGN answers again (after {self.failing} failed tries)")
            self._gap(self.last_ok, got)               # the whole time it didn't answer
        elif data and len(new) == len(data) and not first:
            self.stats["full_pages"] += 1              # every tweet on the page was new: some may have been missed
            oldest = min((_num(x.get("tw_timestamp")) or got * 1000) / 1000 for x in new)
            self._gap(self.last_ok, oldest)
        for x in new:
            self._remember(x["id"])
            row = row_of(x, got)
            if row is None:
                self.stats["other_chains"] += 1
                continue
            self.store.append("xcalls", row, got)
            self.stats["saved"] += 1
        self.failing = 0
        self.last_ok = got
        self.next_wait = XFEED_EVERY_S
        return True

    def run(self):
        while not self.stop.is_set():
            try:
                ok = self.step(self.clock())
            except Exception as e:  # noqa: BLE001 -- never let the thread die on one odd answer
                ok = self._fail(f"{type(e).__name__}: {str(e)[:120]}")
            self.stop.wait(XFEED_EVERY_S if ok else self.next_wait)
