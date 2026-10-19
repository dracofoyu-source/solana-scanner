"""What GMGN's list recorders share (smart-money trades, Telegram calls): built exactly like tracker/xfeed.py.

One request every EVERY_S to a public GMGN list (no sign-in, a browser identity); every new item becomes one line in
the KIND day files, with `seen` = when the answer arrived (a live clue may only use what was seen by then). When the
recorder may have missed some -- GMGN didn't answer, or a page came back with only new items -- the window goes into
the tracker's gaps table (reason REASON). A refusal (403/429) waits BACKOFF_S, other errors RETRY_S, logged once per
streak. After a restart it reads back the whole UTC day files of now and now - PRIME_S, so an item is saved once.
Never trades; never stalls the rest of the recording. xfeed.py stays as it is (its own copy of this pattern).
"""
import collections
import threading
import time
from datetime import datetime, timezone

import requests

from tracker.dataset import _files, _read
from tracker.xfeed import HEADERS


class GmgnFeed(threading.Thread):
    NAME = KIND = REASON = URL = None   # thread name, day-file kind, gaps reason, list address
    PARAMS = ()
    EVERY_S, BACKOFF_S, RETRY_S = 15, 120, 30
    SEEN_MAX = 5000                     # item keys remembered (oldest forgotten first)
    PRIME_S = 86400                     # a restart reads back the whole day files of now and now - PRIME_S (UTC days)

    # each recorder says how to name an item, when it happened and what to save
    @staticmethod
    def key(x):
        """The item's key in the answer (None: not a usable item)."""
        raise NotImplementedError

    @staticmethod
    def saved_key(r):
        """The same key, from a saved line."""
        raise NotImplementedError

    @staticmethod
    def when(x):
        """When the item happened (s), or None."""
        raise NotImplementedError

    def row(self, x, seen, page):
        """The line to save, or None (counted as skipped). page = the whole answer, for items that come in groups."""
        raise NotImplementedError

    def __init__(self, store, session=None, log=print, clock=time.time, data_dir=None):
        super().__init__(daemon=True, name=self.NAME)
        self.store, self.log, self.clock = store, log, clock
        self.session = session or requests.Session()
        self.session.headers.update(HEADERS)
        self.stats = {"polls": 0, "saved": 0, "skipped": 0, "full_pages": 0, "errors": 0}
        self.seen = collections.OrderedDict()          # item keys, oldest first
        self.failing = 0                               # failed polls in a row (logged once per streak)
        self.last_ok = None                            # when GMGN last answered: a blind window starts there
        self.next_wait = self.EVERY_S
        self.stop = threading.Event()
        if data_dir is not None:
            try:
                self.prime(data_dir, clock())
            except Exception as e:  # noqa: BLE001 -- a bad old file must never keep the tracker from starting
                log(f"{self.NAME}: couldn't read back saved lines ({type(e).__name__}); a few may be saved twice")

    def prime(self, data_dir, now):
        """Remember the items already saved lately, so a restart doesn't save them twice."""
        days = {datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d") for t in (now, now - self.PRIME_S)}
        for p in _files(data_dir, self.KIND, days):
            for r in _read(p):
                k = self.saved_key(r)
                if k:
                    self._remember(k)

    def _remember(self, k):
        self.seen[k] = None
        while len(self.seen) > self.SEEN_MAX:
            self.seen.popitem(last=False)

    def _fail(self, why, refused=False):
        self.stats["errors"] += 1
        self.failing += 1
        self.next_wait = self.BACKOFF_S if refused else self.RETRY_S
        if self.failing == 1:
            self.log(f"{self.NAME}: GMGN didn't answer ({why}); trying again in {self.next_wait}s")
        return False

    def _gap(self, start, end):
        if start is not None and end is not None and end > start:
            self.store.add_gap(start, end, self.REASON)

    def step(self, now):
        """One poll. True when GMGN answered with a list, False otherwise."""
        first = self.stats["polls"] == 0
        self.stats["polls"] += 1
        try:
            r = self.session.get(self.URL, params=self.PARAMS, timeout=15)
        except requests.RequestException as e:
            return self._fail(type(e).__name__)
        if r.status_code != 200:
            return self._fail(f"HTTP {r.status_code}", refused=r.status_code in (403, 429))
        try:
            body = r.json()
        except ValueError:
            return self._fail("not JSON")
        data = body.get("data") if isinstance(body, dict) else None
        page = data.get("list") if isinstance(data, dict) else None
        if not isinstance(page, list):
            return self._fail("no list")
        got = self.clock()                             # seen = when the answer arrived, never earlier
        items = {}                                     # key -> item, each once, in page order
        for x in page:
            k = self.key(x) if isinstance(x, dict) else None
            if k:
                items.setdefault(k, x)
        new = [(k, x) for k, x in items.items() if k not in self.seen]
        if self.failing:
            self.log(f"{self.NAME}: GMGN answers again (after {self.failing} failed tries)")
            self._gap(self.last_ok, got)               # the whole time it didn't answer
        elif items and len(new) == len(items) and not first:
            self.stats["full_pages"] += 1              # every item on the page was new: some may have been missed
            self._gap(self.last_ok, min((self.when(x) or got) for _, x in new))
        for k, x in new:
            self._remember(k)
            row = self.row(x, got, page)
            if row is None:
                self.stats["skipped"] += 1
                continue
            self.store.append(self.KIND, row, got)
            self.stats["saved"] += 1
        self.failing = 0
        self.last_ok = got
        self.next_wait = self.EVERY_S
        return True

    def run(self):
        while not self.stop.is_set():
            try:
                ok = self.step(self.clock())
            except Exception as e:  # noqa: BLE001 -- never let the thread die on one odd answer
                ok = self._fail(f"{type(e).__name__}: {str(e)[:120]}")
            self.stop.wait(self.EVERY_S if ok else self.next_wait)
