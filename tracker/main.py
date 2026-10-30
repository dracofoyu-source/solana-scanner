"""The tracker process: feed + snapshots + two pump.fun workers (trade downloads; grades), driven by checkpoints saved
in SQLite.

Start: start_tracker.ps1 (or `python -m tracker.main`). Stop: stop_tracker.ps1 (creates data/v1/STOP).
Watch-only: no wallet, no keys, never trades.
"""
import collections
import functools
import itertools
import os
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from tracker.api import ApiThread, RunningCache, dex_fetcher
from tracker.config import (API_PORT, AUDIT_EVERY_DAYS, AUDIT_N, DATA_DIR, DEX_BURST, DEX_LIST_BURST, DEX_LIST_PER_MIN,
                            DEX_PER_MIN, FLUSH_S, GRADE5M_AGE_H, GRADE_LATE_H, PRIO, PUMP_BURST, PUMP_CANDLE_PER_MIN,
                            PUMP_CANDLES, PUMP_TRADES, PUMP_TRADES_BURST, PUMP_TRADES_PER_MIN, TRADE_AGES_MIN)
from tracker.feed import Feed
from tracker.grader import audit_job, audit_mints, grade1m_job, grade5m_job, is_candidate
from tracker.http import Http
from tracker.jobs import Job, JobQueue, Worker
from tracker.limiter import TokenBucket
from tracker.smartfeed import SmartFeed
from tracker.snapshots import Snapshotter
from tracker.store import Store
from tracker.tgfeed import TgFeed
from tracker.trades import decided_now, fetch_reason, trade_job
from tracker.xfeed import XFeed

# the pump.fun budget is keyed by the URLs' own host: a host without a bucket would have no limit at all (29 Oct switch).
# Its trade list has a lane of its own (Http.lane, 30 Oct); the candles (and any other pump.fun path) use the host's.
PUMP_HOST, DEX_HOST = urlsplit(PUMP_TRADES).netloc, "api.dexscreener.com"
PUMP_TRADES_LANE = PUMP_HOST + "/" + urlsplit(PUMP_TRADES).path.lstrip("/").split("/", 1)[0]
assert urlsplit(PUMP_CANDLES).netloc == PUMP_HOST, "the candles must use the pump.fun host's budget"
PUMP_KINDS = ("grade1m", "trades", "grade5m")
GMGN_FEEDS = {"xfeed": XFeed, "smartfeed": SmartFeed, "tgfeed": TgFeed}   # recorders of GMGN's public lists


def log(msg):
    print(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


class Tracker:
    def __init__(self, data_dir=DATA_DIR, clock=time.time, http=None, start_threads=True, disk_free_gb=None,
                 api_port=API_PORT, live=False, xfeed_session=None, smart_session=None, tg_session=None):
        self.dir = Path(data_dir)
        self.clock = clock
        self.store = Store(self.dir, clock=clock, disk_free_gb=disk_free_gb)
        self.buckets = {PUMP_HOST: TokenBucket(PUMP_CANDLE_PER_MIN, PUMP_BURST),     # the candle lane (30 Oct)
                        PUMP_TRADES_LANE: TokenBucket(PUMP_TRADES_PER_MIN, PUMP_TRADES_BURST),
                        DEX_HOST: TokenBucket(DEX_PER_MIN, DEX_BURST, on_demand_per_min=DEX_LIST_PER_MIN,
                                              on_demand_burst=DEX_LIST_BURST)}
        # one Http per thread (sessions aren't thread-safe), all sharing the same per-host buckets
        self.http = http or Http(self.buckets, log=log)
        self.dex_http = http or Http(self.buckets, log=log)
        self.trade_http = http or Http(self.buckets, log=log)
        # two queues, one worker each: grades wait on pump.fun's small candle budget, trade downloads on their own lane
        self.queue = JobQueue(clock=clock)
        self.trade_queue = JobQueue(clock=clock)
        self.feed = Feed(self.store, log=log)
        self.snapshotter = Snapshotter(self.store, self.dex_http, log=log)
        # GMGN's public lists, recorded for later clues (owner 17 Oct): X tweets that name a coin, smart-money trades,
        # Telegram calls. Each has its own session.
        self.gmgn_sessions = {"xfeed": xfeed_session, "smartfeed": smart_session, "tgfeed": tg_session}
        self.xfeed = XFeed(self.store, session=xfeed_session, log=log, data_dir=self.dir)
        self.smartfeed = SmartFeed(self.store, session=smart_session, log=log, data_dir=self.dir)
        self.tgfeed = TgFeed(self.store, session=tg_session, log=log, data_dir=self.dir)
        self.worker = Worker(self.queue, log=log)
        self.trade_worker = Worker(self.trade_queue, log=log, name="pump-trades")
        self.api_port = api_port
        # the running list's DexScreener calls use the same bucket (a 429 pauses both) but only its on-demand
        # allowance, so they never take the snapshots' calls and the snapshots never starve the list
        self.running = RunningCache(dex_fetcher(http or Http(self.buckets, log=log)), clock=clock)
        self.api = self._api_thread()
        self.seq = itertools.count()
        self.start_threads = start_threads
        self.started = set()
        self.revived = collections.Counter()
        now = clock()
        self.last_tick = None
        self.last_flush = self.last_hb = self.last_status = now
        self.last_prune = 0.0                               # prune once right after start, then daily
        # stage 3: live rows + the owner's chosen ideas -> alerts (data/v1/alerts.db). It must never stop the
        # recording: its heavy libraries load only when it is on, and any failure just switches it off.
        self.live, self.live_off = None, None
        if live:
            try:
                from tracker.scanner import LiveRunner      # pandas / scikit-learn: only when the live part is on
                self.live = LiveRunner(self.store, self.dir, self.dir.parent / "lab", log=log, clock=clock,
                                       http=http or Http(self.buckets, log=log))    # its own session, same budget
            except Exception as e:  # noqa: BLE001
                self._drop_live(f"not started ({type(e).__name__}: {str(e)[:200]})")

    def live_status(self):
        """For /api/status (the Radar tab): is the live alerts part on, its status words, how many ideas can
        actually alert right now ("ideas"; 0 while it starts, when nothing is live, or when it is off), and which
        practice version is making practice picks (learning only, never alerts; None when none is) -- with why not
        ("why_off", plain words; None when one is)."""
        live = self.live
        if live is not None:
            on = live.state == "on"
            return {"on": on, "text": live.status_text(self.clock()), "ideas": self._live_ideas(live) if on else 0,
                    "practice": self._practice(live) if on else {"version": None,
                                                                  "why_off": f"the live part is {live.state}"}}
        return {"on": False, "text": f"off: {self.live_off}" if self.live_off else "off", "ideas": 0,
                "practice": {"version": None, "why_off": f"the live part is off: {self.live_off}" if self.live_off
                             else "the live part is off"}}

    @staticmethod
    def _practice(live):
        try:
            version = live.practice_version()
            return {"version": version, "why_off": None if version else live.practice_why_off()}
        except Exception:  # noqa: BLE001 -- the status page must answer anyway
            return {"version": None, "why_off": "the tracker's practice state can't be read"}

    @staticmethod
    def _live_ideas(live):
        tries = getattr(live, "tries", None)                # None until the runner has read the owner's ideas
        if tries is None or getattr(tries, "status", None) != "live":
            return 0
        return len(getattr(tries, "tries", None) or ())

    def _drop_live(self, reason):
        """The live part is off for good (until a restart); the recording carries on."""
        live, self.live = self.live, None
        self.live_off = reason
        if live is not None:
            try:
                live.stop()                                 # stops hearing, writes its last counters, closes its book
            except Exception:  # noqa: BLE001
                try:
                    self.store.unlisten(live._hear)
                except Exception:  # noqa: BLE001
                    pass
        log(f"live: switched off -- {reason} (the tracker keeps recording)")

    # ---------------------------------------------------------------- scheduling
    @staticmethod
    def _order(kind, age, due):
        """Trades: younger coin ages first (their trades are cheapest to get and matter most), then the most
        recently due -- under overload the stale ones expire instead of starving the fresh ones. Grades: by due."""
        return age * 1e10 - due if kind == "trades" else due

    def _job(self, kind, mint, age, due, deadline, fn, prio=None):
        return Job(PRIO[kind] if prio is None else prio, self._order(kind, age, due), next(self.seq), kind=kind, fn=fn,
                   deadline=deadline, on_drop=functools.partial(self.store.finish, mint, kind, age, 4))

    @staticmethod
    def _grade_prio(kind, coin, now):
        """A 24 h grade hours overdue (a backlog after an outage) waits behind the live trade downloads."""
        if kind == "grade5m" and coin is not None and now > coin["created"] + (GRADE5M_AGE_H + GRADE_LATE_H) * 3600:
            return PRIO["grade_late"]
        return None

    def schedule_pump(self, now):
        added = 0
        for kind in PUMP_KINDS:
            for r in self.store.take_due(kind, now, 200):
                m, age = r["mint"], r["age_min"]
                if kind != "trades":
                    coin = self.store.coin(m)
                    if coin is None or not is_candidate(coin):   # no download needed: settle it right here
                        self.store.finish(m, kind, age, 3)
                        if kind == "grade5m":
                            self.store.drop_candles1m(m)
                        continue
                else:
                    # owner 20 Oct: a coin that needs no download is settled here too, so it can't wait in the queue
                    # and expire as "dropped" (~98% of the 593 'dropped' on 20 Oct needed nothing)
                    coin = self.store.coin(m)
                    if decided_now(coin, age) and (coin is None or fetch_reason(coin, age) is None):
                        self.store.finish(m, kind, age, 3)
                        continue
                if kind == "trades":
                    fn = functools.partial(trade_job, self.store, self.trade_http, m, age)
                    self.trade_queue.put(self._job(kind, m, age, r["due"], r["deadline"], fn))
                else:
                    job = grade1m_job if kind == "grade1m" else grade5m_job
                    fn = functools.partial(job, self.store, self.http, m)
                    self.queue.put(self._job(kind, m, age, r["due"], r["deadline"], fn,
                                             prio=self._grade_prio(kind, coin, now)))
                added += 1
        last = self.store.meta_get("last_audit")
        if last is None:
            self.store.meta_set("last_audit", now)          # first start: begin the weekly clock
        elif now - float(last) >= AUDIT_EVERY_DAYS * 86400:
            for m in audit_mints(self.store, AUDIT_N, now):
                self.queue.put(Job(PRIO["audit"], now, next(self.seq), kind="audit",
                                   fn=functools.partial(audit_job, self.store, self.http, m)))
                added += 1
            self.store.meta_set("last_audit", now)
        return added

    # ---------------------------------------------------------------- lifecycle
    def on_start(self, now):
        stale = self.dir / "STOP"
        if stale.exists():                                  # left over from an earlier stop: don't exit at once
            stale.unlink()
        self.retired = self.store.skip_obsolete("trades", TRADE_AGES_MIN)   # ages from before a schedule change
        n = self.store.requeue_queued()
        hb = self.store.meta_get("heartbeat")
        if hb is not None and now - float(hb) > 120:
            self.store.add_gap(float(hb), now, "down")
        self.store.meta_set("heartbeat", now)
        return n

    def check_stop(self):
        stop = self.dir / "STOP"
        if not stop.exists():
            return False
        self.store.flush()
        self.store.close()
        stop.unlink()
        pid = self.dir / "tracker.pid"
        if pid.exists():                                    # a stale pid could later point at another program
            pid.unlink()
        return True

    # ---------------------------------------------------------------- threads
    def _api_thread(self):
        """The first API thread and any revived one are built the same way (same running list, same live status)."""
        return ApiThread(self.dir / "tracker.db", self.api_port, log=log, running=self.running,
                         live_status=self.live_status)

    def _new_thread(self, name):
        old = getattr(self, name)
        if name == "api":
            new = self._api_thread()
            new.stats = old.stats
            return new
        if name == "worker":
            new = Worker(self.queue, log=log)
            new.done, new.crashed = old.done, old.crashed       # keep the counters across the restart
            return new
        if name == "trade_worker":
            new = Worker(self.trade_queue, log=log, name="pump-trades")
            new.done, new.crashed = old.done, old.crashed       # keep the counters across the restart
            return new
        if name in GMGN_FEEDS:
            new = GMGN_FEEDS[name](self.store, session=self.gmgn_sessions[name], log=log)
            new.stats, new.seen = old.stats, old.seen           # same counters, and nothing saved twice
            return new
        new = Feed(self.store, log=log) if name == "feed" else Snapshotter(self.store, self.dex_http, log=log)
        new.stats = old.stats
        return new

    def start_thread(self, name):
        getattr(self, name).start()
        self.started.add(name)

    def check_threads(self):
        """A thread that died (an unexpected error) is replaced, so recording never silently stops."""
        for name in sorted(self.started):
            if not getattr(self, name).is_alive():
                setattr(self, name, self._new_thread(name))
                getattr(self, name).start()
                self.revived[name] += 1
                log(f"thread {name} had stopped -- restarted ({self.revived[name]} so far)")

    def status_line(self):
        def added(*counts):
            # the workers add keys to these while we read: dict() copies each in one step first (a Python loop over
            # the live dict could raise "dictionary changed size during iteration")
            out = {}
            for c in [dict(c) for c in counts]:
                for k, v in c.items():
                    out[k] = out.get(k, 0) + v
            return out
        lanes = {}                                          # both workers' calls, per lane (candles = the host's budget)
        if isinstance(self.http, Http):
            for name, key in (("candles", PUMP_HOST), ("trades", PUMP_TRADES_LANE)):
                lanes[name] = added(*(h.stats.get(key, {}) for h in (self.http, self.trade_http)))
        pump = added(*lanes.values())                       # the two lanes added up, as the line always showed
        free = self.store.disk_free_gb()
        n, oldest = self.store.backlog(("grade1m", "grade5m"), self.clock())
        grades = f"grade_backlog={n}" + (f" (oldest {(self.clock() - oldest) / 60:.0f} min)" if n else "")
        revived = f" revived={dict(self.revived)}" if self.revived else ""
        revived += f" api={'up' if self.api.stats['up'] else 'down'} running={self.running.stats}"
        live = f" live={self.live.status_text(self.clock())}" if self.live else \
            (f" live=off: {self.live_off}" if self.live_off else "")
        line = (f"status feed={self.feed.stats} snaps={self.snapshotter.stats} x={self.xfeed.stats} "
                f"smart={self.smartfeed.stats} tg={self.tgfeed.stats} pump={dict(pump)} pump_lanes={lanes}{revived} "
                f"done={added(self.worker.done, self.trade_worker.done)} "
                f"dropped={added(self.queue.dropped, self.trade_queue.dropped)} "
                f"queue={self.queue.qsize()} trade_queue={self.trade_queue.qsize()} "
                f"{grades} free_gb={free:.1f}{live}")
        return line + ("" if self.store.disk_ok() else " LOW DISK -- trades/candles paused")

    def tick(self, now):
        """One pass of the main loop. Returns True when a STOP file asked the tracker to exit."""
        if self.last_tick is not None and now - self.last_tick > 120:
            self.store.add_gap(self.last_tick, now, "sleep")    # the PC slept: the process was frozen, not restarted
        self.last_tick = now
        try:
            self.schedule_pump(now)
            if now - self.last_flush >= FLUSH_S:
                self.store.flush(); self.last_flush = now
            if now - self.last_hb >= 60:
                self.store.meta_set("heartbeat", now); self.last_hb = now
            if now - self.last_status >= 600:
                log(self.status_line()); self.last_status = now
            if now - self.last_prune >= 86400:
                self.store.prune(now - 2 * 86400); self.last_prune = now
            self.check_threads()
        except Exception as e:  # noqa: BLE001 -- keep running; the next pass retries
            log(f"main loop error {type(e).__name__}: {str(e)[:200]}")
        if self.live:
            try:
                self.live.tick(now)                         # catches its own errors; this is the last safety net
            except Exception as e:  # noqa: BLE001
                self._drop_live(f"{type(e).__name__}: {str(e)[:200]}")
        if (self.dir / "STOP").exists():
            # stop writers first, then flush + close
            for t in (self.feed, self.snapshotter, self.xfeed, self.smartfeed, self.tgfeed, self.worker,
                      self.trade_worker, self.api):
                t.stop.set()
            # not GMGN's: a request in flight may take 15 s
            for t in (self.snapshotter, self.worker, self.trade_worker, self.api):
                if t.is_alive():
                    t.join(timeout=10)
            if self.live:
                try:
                    self.live.stop()
                except Exception as e:  # noqa: BLE001
                    log(f"live stop error {type(e).__name__}: {str(e)[:200]}")
            self.check_stop()
            log("tracker stopped (STOP file)")
            return True
        return False

    def run_forever(self):
        now = self.clock()
        requeued = self.on_start(now)
        log(f"tracker start pid={os.getpid()} data={self.dir} requeued={requeued} retired={self.retired}")
        (self.dir / "tracker.pid").write_text(str(os.getpid()))
        if self.start_threads:
            for name in ("feed", "snapshotter", "xfeed", "smartfeed", "tgfeed", "worker", "trade_worker", "api"):
                self.start_thread(name)
        self.start_live()
        while not self.tick(self.clock()):
            time.sleep(2)

    def start_live(self):
        if self.live:
            try:
                self.live.start()                           # rebuilds in the background; recording isn't held up
            except Exception as e:  # noqa: BLE001
                self._drop_live(f"start failed ({type(e).__name__}: {str(e)[:200]})")


if __name__ == "__main__":
    Tracker(live=True).run_forever()
