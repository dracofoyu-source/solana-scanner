"""Stage 3: the live part of the tracker -- the store's events become rows, the owner's chosen ideas score them, and
every alert is written to the alert book before its outcome is known.

Inside the tracker process: the store hands every saved launch, graduation, snapshot, trade download, candle fetch,
grade and settled trade checkpoint to `LiveRunner` (it only queues them). The main loop calls `tick(now)`: it feeds
the queue into LiveContext, asks which rows are due, and scores them with LiveTries. At start the live context is
rebuilt from the files in a background thread while the queue collects what happens meanwhile; a runner's early
buyers are read from its day files by a second background thread. Anything that goes wrong switches the live part
off ("off: <reason>" in the status line) and the tracker keeps recording as before. Nothing here trades.

Practice picks (tracker/practice.py; learning only, never a buy signal, never shown to customers): after the real
ideas, the same rows go to the current practice version's tries, and its picks go to their own book (practice.db),
graded like the alerts. A practice problem is logged once per streak and counted -- it never touches the real alerts,
the live part's state or the recording.
"""
import collections
import json
import queue
import re
import sqlite3
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

from tracker.alerts import AlertBook
from tracker.config import GRADE_GIVE_UP_H
from tracker.dataset import _files, _inflate, _next_member
from tracker.live_context import SNAP_WAIT_S, TEN, TEN_FALLBACK_S, LiveContext, _day, _next_day, wallet_lookup
from tracker.live_tries import LIVE_FILE, LiveTries
from tracker.practice import BOOK_FILE as PRACTICE_BOOK, MAX_PER_DAY as PRACTICE_MAX_PER_DAY, PracticeWatch

# An alert later than this after its moment T is not the situation the lab tested (its paper test buys a minute after
# T): skipped and counted as "late". 2/5-minute rows are normally scored a few seconds after T (once the snapshots due
# before T are done); the 10-minute row of a busy coin waits for its download, which lands a median 92 s after T
# (90% within 300 s on the real data, 16 Oct).
LIVE_MAX_LATE_S = {2: 90, 5: 90, 10: 300}
TRIES_RECHECK_S = 300             # live.json is re-read when it changes, and re-verified this often anyway
PRUNE_EVERY_S = 600
COUNTS_EVERY_S = 60
EVENT_BACKLOG_MAX = 50_000        # ~10+ minutes of events: a live part that can't keep up switches off instead
_MOMENT = re.compile(r"@T(\d+)")
# The start-up rebuild parses ~100 MB of JSON in a background thread. Python lets one thread run at a time, and the
# recorder's database work hands the interpreter back and forth hundreds of times per download -- so while the rebuild
# runs it gets short, frequent turns (switch interval) and the rebuild rests 2 ms after every 10 ms of work.
REBUILD_SWITCH_S, PACE_WORK_S, PACE_REST_S = 0.0005, 0.010, 0.002


class Pacer:
    """Called between units of heavy work: rests now and then so other threads (the recorder) keep their pace."""
    def __init__(self, work_s=PACE_WORK_S, rest_s=PACE_REST_S):
        self.work_s, self.rest_s = work_s, rest_s
        self.since = time.perf_counter()
        self.rested = 0

    def __call__(self):
        if time.perf_counter() - self.since >= self.work_s:
            time.sleep(self.rest_s)
            self.rested += 1
            self.since = time.perf_counter()


def _ro(db_path):
    return sqlite3.connect("file:" + quote(Path(db_path).as_posix(), safe="/:") + "?mode=ro", uri=True, timeout=10,
                           check_same_thread=False)


def _matching_rows(path, needle, pace=None):
    """dataset._read, but only lines containing `needle` are parsed (a whole day of trades is ~40 MB of gzip; the coin
    we want is a few lines of it). Damaged gzip members are handled the same way. pace() between lines."""
    pace = pace or (lambda: None)
    try:
        raw = memoryview(Path(path).read_bytes())
    except OSError:
        return
    pos = 0
    while pos < len(raw):
        out, end = _inflate(raw, pos, len(raw))
        if end is None:
            nxt = _next_member(raw.obj, pos + 1)
            out, _ = _inflate(raw, pos, nxt)
            out = out[:out.rfind(b"\n") + 1]
            end = nxt
        for line in out.splitlines():
            pace()
            if needle in line:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict):
                    yield r
        pos = end


def trades_of(data_dir, mint, days, pace=None):
    """One coin's saved trades over these day files, merged exactly as dataset.load_trades merges them."""
    best = {}
    for p in _files(data_dir, "trades", days):
        for r in _matching_rows(p, mint.encode(), pace):
            if r.get("mint") != mint:
                continue
            copies = collections.defaultdict(list)
            for x in r.get("new") or []:
                copies[(x[0], x[1], x[2], x[3], x[4])].append(tuple(x))
            for key, lst in copies.items():
                if len(lst) > len(best.get(key, ())):
                    best[key] = lst
    return sorted((x for lst in best.values() for x in lst), key=lambda x: (x[0], x[7] or 0))


GRADE_EVERY_S = 600              # alerts are graded 25.5 h after launch: a pass every 10 minutes is plenty


class LiveRunner:
    def __init__(self, store, data_dir, lab_dir, log=print, trade_feed=False, alert_book=None, tries_loader=None,
                 http=None, clock=time.time, practice_book=None, practice_loader=None):
        """http: an Http of its own (sharing the tracker's per-host budget) for the few candle fetches the alert grader
        makes itself; None = alerts of coins the tracker doesn't grade wait, then 'no price data'. practice_loader:
        tracker.practice.load unless a test gives its own."""
        self.store, self.dir, self.lab_dir, self.log = store, Path(data_dir), Path(lab_dir), log
        self.http, self.clock = http, clock
        self._halt = threading.Event()
        self.trade_feed = trade_feed
        self.load_tries = tries_loader or (lambda lab_dir, trade_feed: LiveTries.load(lab_dir, trade_feed=trade_feed))
        self.book = alert_book                              # opened at start(): nothing here touches the disk
        self.events = collections.deque()
        self.state = "not started"
        self.lc = None
        self.tries = None
        self._ready = self._failed = None
        self._last_now = None                              # the time of the last tick (dates counters at stop)
        self._live_mtime, self._tries_at = None, None
        self._pruned = self._counted = 0.0
        self.counts = collections.Counter()               # (try_id, kind) -> n, written to the book every minute
        self.c5m_at = {}                                    # mint -> first 5-minute candle fetch (the lab's grade time)
        self.runners_asked = set()
        self.runner_jobs = queue.Queue()
        self.alerts_today = collections.Counter()           # day -> alerts written (for the status line)
        # practice picks: learning only, never a buy signal; their own book, opened at start()
        self.practice = PracticeWatch(self.lab_dir, trade_feed=trade_feed, log=log, loader=practice_loader)
        self.practice_book, self.practice_off = practice_book, None
        self.practice_tries = None                          # the version's LiveTries, once read
        self.practice_counts = collections.Counter()        # (try_id, kind) -> n, written with the real counters
        self.practice_today = collections.Counter()         # day -> practice picks written
        self.practice_per_try = collections.Counter()       # try_id -> picks saved on practice_day (the daily cap)
        self.practice_day = None                            # the UTC day practice_per_try is for
        self.practice_errors = 0
        self.practice_failing = None                        # the last error's words while a streak lasts
        self.practice_failing_steps = set()                 # the steps that failed and haven't worked since

    # ---------------------------------------------------------------- start / stop
    def start(self, background=True):
        """Listen to the store (it flushes its files first), then rebuild what was known at that moment. Never raises:
        a failure switches the live part off."""
        try:
            if self.book is None:
                self.book = AlertBook(self.dir / "alerts.db")
            now = self.store.listen(self._hear)
        except Exception as e:  # noqa: BLE001
            self._off(f"start failed ({type(e).__name__}: {str(e)[:200]})")
            return None
        self.state = "starting"
        self._open_practice()
        threading.Thread(target=self._runner_loader, daemon=True, name="live-runners").start()
        threading.Thread(target=self._grade_loop, daemon=True, name="live-grader").start()
        if background:
            threading.Thread(target=self._rebuild, args=(now,), daemon=True, name="live-start").start()
        else:
            self._rebuild(now)
        return now

    def _open_practice(self):
        """The practice book (practice.db). If it can't be opened there are no practice picks; the real part goes on."""
        if self.practice_book is not None:
            return
        try:
            self.practice_book = AlertBook(self.dir / PRACTICE_BOOK)
        except Exception as e:  # noqa: BLE001
            self.practice_off = f"{PRACTICE_BOOK} can't be opened ({type(e).__name__}: {str(e)[:150]})"
            self._practice_log(f"practice: off -- {self.practice_off} (real alerts unaffected)")

    def _grade_loop(self):
        """Background: grade alerts (and practice picks) whose 24 h are over (tracker/alert_grader.py). Never touches
        the live context."""
        real, practice = self._graders()
        while not self._halt.wait(GRADE_EVERY_S if real.passes else 60):
            if self.state.startswith("off"):
                return
            self._grade_pass(real, practice)

    def _graders(self):
        from tracker.alert_grader import AlertGrader
        real = AlertGrader(self.book, self.store, self.dir, http=self.http, log=self.log, pace=Pacer())
        practice = None
        if self.practice_book is not None:
            practice = AlertGrader(self.practice_book, self.store, self.dir, http=self.http, pace=Pacer(),
                                   log=lambda m: self._practice_log(m.replace("live:", "practice:", 1)
                                                                    .replace("alert(s)", "practice pick(s)")))
        return real, practice

    def _grade_pass(self, real, practice):
        """One grading pass: the real alerts first, then the practice picks (their errors never reach the real ones)."""
        try:
            real.grade_due(self.clock())
        except Exception as e:  # noqa: BLE001 -- grading must never touch the recording
            self.log(f"live: grading error {type(e).__name__}: {str(e)[:200]}")
        if practice is not None:
            try:
                practice.grade_due(self.clock())
            except Exception as e:  # noqa: BLE001
                self._practice_log(f"practice: grading error {type(e).__name__}: {str(e)[:200]}")
        real.passes += 1

    def stop(self):
        self._halt.set()
        self.store.unlisten(self._hear)
        try:
            if self.book is not None:
                try:
                    self._flush_counts(self._last_now)        # dated by the last pass, like every other count
                finally:
                    self.book.close()
        finally:
            if self.practice_book is not None:
                try:
                    self.practice_book.close()
                except Exception:  # noqa: BLE001
                    pass

    def _hear(self, kind, payload):
        self.events.append((kind, payload))                 # called under the store's lock: queue only

    def _rebuild(self, now):
        old = sys.getswitchinterval()
        sys.setswitchinterval(REBUILD_SWITCH_S)
        try:
            trades_done, dex_done = self._settled_young(now)
            lc, report = LiveContext.rebuild(self.dir, now, wallet_id=wallet_lookup(self.dir / "tracker.db"),
                                             settled=trades_done, settled_dex=dex_done, pace=Pacer())
            if not self.state.startswith("off"):               # switched off meanwhile: let the memory go
                self._ready = (lc, report)
        except Exception as e:  # noqa: BLE001
            self._failed = f"start-up failed ({type(e).__name__}: {str(e)[:200]})"
        finally:
            sys.setswitchinterval(old)

    def _settled_young(self, now):
        """Young coins' finished checkpoints, from the database: ({mint} whose 10-minute trade checkpoint is done,
        {mint: {snapshot ages done}})."""
        db = _ro(self.dir / "tracker.db")
        try:
            rows = db.execute("SELECT k.mint, k.kind, k.age_min FROM checkpoints k JOIN coins c ON c.mint = k.mint "
                              "WHERE k.state IN (2, 3, 4) AND k.kind IN ('trades', 'dex') AND c.created >= ?",
                              (now - TEN_FALLBACK_S - 300,)).fetchall()
        finally:
            db.close()
        trades = {m for m, kind, age in rows if kind == "trades" and age == TEN}
        dex = collections.defaultdict(set)
        for m, kind, age in rows:
            if kind == "dex":
                dex[m].add(age)
        return trades, dict(dex)

    def _off(self, reason):
        self.state = f"off: {reason}"
        self._halt.set()
        try:
            self.store.unlisten(self._hear)                  # first stop hearing, then drop what was heard
        except Exception:  # noqa: BLE001
            pass
        self.events.clear()
        self.lc, self._ready = None, None
        try:
            self.log(f"live: switched off -- {reason} (the tracker keeps recording)")
        except Exception:  # noqa: BLE001
            pass

    # ---------------------------------------------------------------- the main-loop step
    def tick(self, now):
        if self.state in ("not started",) or self.state.startswith("off"):
            return
        self._last_now = now
        try:
            if len(self.events) > EVENT_BACKLOG_MAX:
                return self._off(f"fell behind ({len(self.events)} events waiting)")
            if self.lc is None:
                if self._failed:
                    return self._off(self._failed)
                if self._ready is None:
                    return                                  # still rebuilding: the queue keeps collecting
                (self.lc, report), self._ready = self._ready, None
                self.state = "on"
                self.log(f"live: on -- {report}")
            self._drain()
            self._check_tries(now)
            self._check_practice(now)
            rows = self.lc.due(now)
            if rows:
                self._score(rows, now)
            if now - self._pruned >= PRUNE_EVERY_S:
                self.lc.prune(now)
                self.c5m_at = {m: t for m, t in self.c5m_at.items() if t >= now - 2 * 3600}
                self._pruned = now
            if now - self._counted >= COUNTS_EVERY_S:
                self._flush_counts(now)
        except Exception as e:  # noqa: BLE001 -- the live part must never stop the recording
            self._off(f"{type(e).__name__}: {str(e)[:200]}")

    def _drain(self):
        lc = self.lc
        while self.events:
            kind, x = self.events.popleft()
            if kind == "launch":
                lc.launch(dict(x, migrated=None))
            elif kind == "migrate":
                lc.migrate(x["mint"], x["migrated"], x.get("instant"), coin=x)
            elif kind == "snapshots":
                lc.snapshot(x)
            elif kind == "trades":
                lc.download(x)
            elif kind == "settled":
                if x.get("kind") == "dex":
                    lc.dex_settled(x["mint"], x["age"], x["state"])
                elif x["state"] in (2, 3, 4):
                    lc.settled(x["mint"], x["age"])
            elif kind == "candles":
                t = x.get("fetched")
                if x.get("interval") == "5m" and x.get("mint") and isinstance(t, (int, float)):
                    self.c5m_at[x["mint"]] = min(t, self.c5m_at.get(x["mint"], t))
            elif kind == "grade":
                m = x["mint"]
                if x.get("runner") and not x.get("audit") and m not in self.runners_asked:
                    self.runners_asked.add(m)
                    self.runner_jobs.put((m, self.c5m_at.get(m)))
            elif kind == "runner":
                mint, t, trades, coin = x
                if lc.runner(mint, t, trades, coin=coin):
                    self.log(f"live: runner {mint} -- its early buyers count as proven from {t:.0f}")
            elif kind == "runner_failed":
                self.log(f"live: runner {x[0]} could not be read ({x[1]})")

    def _runner_loader(self):
        """Background: a runner's coin row + all its saved downloads (launch day and the next), then back to the queue.
        Grade time = its first 5-minute candle fetch, or (none saved) the give-up time -- the lab's own rule."""
        db = None
        while True:
            mint, c5m = self.runner_jobs.get()
            try:
                db = db or _ro(self.dir / "tracker.db")
                db.row_factory = sqlite3.Row
                row = db.execute("SELECT * FROM coins WHERE mint = ?", (mint,)).fetchone()
                if row is None:
                    raise LookupError("not in the database")
                coin = dict(row)
                day = _day(coin["created"])
                trades = trades_of(self.dir, mint, {day, _next_day(day)}, pace=Pacer())
                t = c5m if c5m is not None else coin["created"] + GRADE_GIVE_UP_H * 3600
                self.events.append(("runner", (mint, t, trades, coin)))
            except Exception as e:  # noqa: BLE001
                self.events.append(("runner_failed", (mint, f"{type(e).__name__}: {str(e)[:120]}")))

    def _check_tries(self, now):
        p = self.lab_dir / LIVE_FILE
        try:
            mtime = p.stat().st_mtime if p.exists() else None
        except OSError:
            mtime = None
        if self.tries is not None and mtime == self._live_mtime and now - self._tries_at < TRIES_RECHECK_S:
            return
        before = (self.tries.status, self.tries.message) if self.tries else None
        self.tries = self.load_tries(self.lab_dir, trade_feed=self.trade_feed)
        self._live_mtime, self._tries_at = mtime, now
        if (self.tries.status, self.tries.message) != before:
            self.log(f"live ideas: {self.tries.status} -- {self.tries.message}")

    def _score(self, rows, now):
        tries = self.tries
        fresh, skipped = [], []
        for r in rows:
            if r.row is None:
                continue
            if r.mint in self.lc.old or r.row.get("instant") == 1:
                self.counts[("all", "excluded")] += 1         # old tokens and instant coins: never tested, never alerted
                continue
            # incomplete: a snapshot or download that the lab's row would hold never came (the cause, so it wins);
            # late: complete, but scored too long after T (a PC sleep, a backlog)
            why = "incomplete" if not r.complete else "late" if r.scored_at - r.due > LIVE_MAX_LATE_S[r.moment] else None
            if why:
                skipped.append((r, why))
                for t in tries.tries:                        # only rows the idea could have fired on
                    if t.moment == r.moment and (t.idea.group == "all" or r.row.get("busy_by_t") == 1):
                        self.counts[(t.try_id, why)] += 1
                continue
            fresh.append(r)
        for tid, _ in tries.not_live:                        # not-live ideas are trade ideas: busy coins only
            m = _MOMENT.search(tid)
            n = sum(1 for r in fresh if m and r.moment == int(m.group(1)) and r.row.get("busy_by_t") == 1)
            if n:
                self.counts[(tid, "not_live")] += n
        if fresh and tries.tries:
            self._alert(tries, fresh, now)
        self._practice_score(fresh, skipped, now)           # after the real ideas; its errors never reach them

    def _alert(self, tries, fresh, now):
        by_row = {(r.mint, r.moment): r for r in fresh}
        fired, scored = tries.evaluate([dict(r.row, mint=r.mint, moment=r.moment) for r in fresh])
        for tid, n in scored.items():
            self.counts[(tid, "scored")] += n
        for f in fired:
            r = by_row[(f["mint"], f["moment"])]
            if self.book.add(_record(f, r, now)):
                self.counts[(f["try_id"], "fired")] += 1
                self.alerts_today[_day(now)] += 1
                self.log(f"ALERT {f['try_id']} {f['mint']} at {f['moment']} min (+{now - r.due:.0f} s): "
                         f"{'; '.join(f['reasons'])}")

    # ---------------------------------------------------------------- practice picks (learning only)
    def _check_practice(self, now):
        """Keep the current practice version loaded (practice.PracticeWatch). Never raises."""
        if self.practice_book is None:
            return
        try:
            self.practice_tries = self.practice.check(now)
        except Exception as e:  # noqa: BLE001
            return self._practice_error(e, "load")
        self._practice_ok("load")                           # check() only returns once the version could be read

    def _practice_score(self, fresh, skipped, now):
        """The rows the real ideas just saw (same exclusions) go to the practice tries; their picks go to practice.db
        only, with the same fields as a real alert. Never raises."""
        p = self.practice_tries
        if self.practice_book is None or p is None or not p.tries:
            return
        try:
            for r, why in skipped:                           # counted like the real ideas' skipped rows
                for t in p.tries:
                    if t.moment == r.moment and (t.idea.group == "all" or r.row.get("busy_by_t") == 1):
                        self.practice_counts[(t.try_id, why)] += 1
            if not fresh:
                return                                       # nothing scored, nothing written: no news either way
            fired, scored = p.evaluate([dict(r.row, mint=r.mint, moment=r.moment) for r in fresh])
        except Exception as e:  # noqa: BLE001 -- a practice problem never reaches the real alerts
            return self._practice_error(e, "score")
        self._practice_ok("score")
        try:
            self._practice_pick(fired, scored, fresh, now)
        except Exception as e:  # noqa: BLE001
            self._practice_error(e, "save")

    def _practice_pick(self, fired, scored, fresh, now):
        by_row = {(r.mint, r.moment): r for r in fresh}
        for tid, n in scored.items():
            self.practice_counts[(tid, "scored")] += n
        day = _day(now)
        if fired and day != self.practice_day:
            # today's picks per try, read from practice.db itself: a restart doesn't reset the daily cap
            self.practice_per_try = collections.Counter(self.practice_book.written_on(day))
            self.practice_day = day
        for f in fired:
            tid = f["try_id"]
            if self.practice_per_try[tid] >= PRACTICE_MAX_PER_DAY:
                self.practice_counts[(tid, "capped")] += 1   # counted, not saved (shown by /api/practice)
                continue
            r = by_row[(f["mint"], f["moment"])]
            added = self.practice_book.add(_record(f, r, now))
            self._practice_ok("save")                        # practice.db took it (or already had it)
            if added:
                self.practice_counts[(tid, "fired")] += 1
                self.practice_today[day] += 1
                self.practice_per_try[tid] += 1
                if self.practice_per_try[tid] == PRACTICE_MAX_PER_DAY:
                    self._practice_log(f"practice: {tid} reached the daily safety cap ({PRACTICE_MAX_PER_DAY} picks "
                                       f"this UTC day) -- its further picks today are counted as capped, not saved "
                                       f"(its cut-off looks far too low)")
                self._practice_log(f"practice pick (learning only, not a buy signal) {tid} {f['mint']} at "
                                   f"{f['moment']} min: {'; '.join(f['reasons'])}")

    def _flush_practice_counts(self, now):
        counts, self.practice_counts = self.practice_counts, collections.Counter()
        if not counts or self.practice_book is None:
            return
        try:
            self.practice_book.count_many(counts, ts=now)
        except Exception as e:  # noqa: BLE001
            return self._practice_error(e, "count")
        self._practice_ok("count")

    def _practice_error(self, e, step):
        """Counted every time; logged once per streak of errors. step: what failed -- "load" (reading the version),
        "score", "save" (writing a pick) or "count" (writing the counters). Real alerts and the live part carry on."""
        self.practice_errors += 1
        first = self.practice_failing is None
        self.practice_failing = f"{type(e).__name__}: {str(e)[:200]}"
        self.practice_failing_steps.add(step)
        if first:
            self._practice_log(f"practice: error {self.practice_failing} -- practice picks skipped until it works "
                               f"again (real alerts and the recording are unaffected)")

    def _practice_ok(self, step):
        """This step just worked. The streak ends only when every step that failed has worked again -- a tick that
        wrote nothing proves nothing."""
        if step not in self.practice_failing_steps:
            return
        self.practice_failing_steps.discard(step)
        if not self.practice_failing_steps:
            self.practice_failing = None
            self._practice_log(f"practice: working again ({self.practice_errors} error(s) so far)")

    def _practice_log(self, msg):
        try:
            self.log(msg)
        except Exception:  # noqa: BLE001
            pass

    def practice_version(self):
        """The practice version making practice picks right now, or None (for /api/status)."""
        p = self.practice_tries
        if self.state != "on" or self.practice_book is None or p is None or p.status != "live" or not p.tries:
            return None
        return p.freeze_id

    def _flush_counts(self, now=None):
        counts, self.counts = self.counts, collections.Counter()
        if counts:
            self.book.count_many(counts, ts=now)              # one transaction, not one disk sync per counter
        if now is not None:
            self._counted = now
        self._flush_practice_counts(now)

    # ---------------------------------------------------------------- status
    def status_text(self, now=None):
        if self.state != "on":
            return self.state
        t = self.tries
        if t is None:
            return "on" + self._practice_text(now)
        today = self.alerts_today.get(_day(now), 0) if now else sum(self.alerts_today.values())
        return (f"on ({t.status}: {len(t.tries)} live, {len(t.not_live)} not live; alerts today {today} UTC)"
                + self._practice_text(now))

    def practice_why_off(self):
        """Why no practice version is making practice picks right now, in plain words; None when one is (for
        /api/status and /api/practice: current.json naming a version doesn't mean the tracker could run it)."""
        if self.state != "on":
            return f"the live part is {self.state}"
        return self._practice_off_words()

    def _practice_off_words(self):
        if self.practice_book is None:
            return self.practice_off or "not started"
        p = self.practice_tries
        if p is None:
            return "not read yet"
        if p.status != "live" or not p.tries:
            return p.message
        return None

    def _practice_text(self, now=None):
        """'; practice <version>: N picks today UTC' -- or why there are no practice picks."""
        off = self._practice_off_words()
        if off is not None:
            return f"; practice off: {off}"
        p = self.practice_tries
        n = self.practice_today.get(_day(now), 0) if now else sum(self.practice_today.values())
        err = f" (failing: {self.practice_failing}; {self.practice_errors} error(s))" if self.practice_failing else ""
        return f"; practice {p.freeze_id}: {n} picks today UTC{err}"


def _record(f, r, now):
    """One fired try on one row, as the alert book keeps it (a real alert and a practice pick alike)."""
    return {"mint": f["mint"], "try_id": f["try_id"], "freeze_id": f["freeze_id"], "moment_min": f["moment"],
            "created": r.created, "due_ts": r.due, "alert_ts": now, "score": f["score"], "threshold": f["threshold"],
            "reasons": f["reasons"], "row": r.row, "ref_price_sol": r.ref.get("price_sol"),
            "ref_mc_usd": r.ref.get("mc_usd"), "sol_usd": r.ref.get("sol_usd")}
