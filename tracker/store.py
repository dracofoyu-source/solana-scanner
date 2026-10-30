"""Tracker state (SQLite, restart-safe) + bulky raw data (buffered gzip JSONL day files).

One connection shared by all threads, every method under one lock. Checkpoint states:
0 pending, 1 queued, 2 done, 3 skipped, 4 dropped, 5 retired (an age no longer in the schedule).
"""
import gzip
import json
import shutil
import sqlite3
import threading
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path

from tracker.config import INSTANT_MIGRATE_S, MIN_FREE_GB

COIN_TYPES = {"mint": "TEXT PRIMARY KEY", "created": "REAL", "creator": "TEXT", "name": "TEXT", "symbol": "TEXT",
              "uri": "TEXT", "initial_buy": "REAL", "sol_amount": "REAL", "mc_sol": "REAL", "instant": "INTEGER DEFAULT 0",
              "migrated": "REAL", "dead": "INTEGER DEFAULT 0", "last_m5": "INTEGER", "last_h1": "INTEGER",
              "last_snap": "REAL", "snap_lo_mc": "REAL", "x2_seen": "INTEGER DEFAULT 0", "last_slot": "INTEGER",
              "trade_fetches": "INTEGER DEFAULT 0", "trades_saved": "INTEGER DEFAULT 0", "graded": "INTEGER DEFAULT 0",
              "source": "TEXT DEFAULT 'live'", "peak_m5": "INTEGER", "snaps": "INTEGER DEFAULT 0",
              "m5_at10": "INTEGER", "peak_at10": "INTEGER"}   # the 10-minute snapshot, for the 10-minute download
COIN_COLS = tuple(COIN_TYPES)
GRADE_COLS = ("alertable", "entry", "peak", "runner", "mins_to_10x", "dip", "p24", "coarse", "graduated", "instant",
              "audit")

SCHEMA = """
CREATE TABLE IF NOT EXISTS coins(mint TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS checkpoints(
  mint TEXT, kind TEXT, age_min REAL, due REAL, deadline REAL, state INTEGER DEFAULT 0,
  PRIMARY KEY(mint, kind, age_min));
CREATE INDEX IF NOT EXISTS ck_due ON checkpoints(kind, state, due);
CREATE TABLE IF NOT EXISTS wallets(id INTEGER PRIMARY KEY, addr TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS candles1m(mint TEXT PRIMARY KEY, blob BLOB);
CREATE TABLE IF NOT EXISTS grades(
  mint TEXT, moment INTEGER, alertable INTEGER, entry REAL, peak REAL, runner INTEGER, mins_to_10x REAL, dip REAL,
  p24 REAL, coarse INTEGER, graduated INTEGER, instant INTEGER, audit INTEGER DEFAULT 0, PRIMARY KEY(mint, moment));
CREATE TABLE IF NOT EXISTS pairs(pair TEXT PRIMARY KEY, mint TEXT, dex TEXT);
CREATE TABLE IF NOT EXISTS gaps(start REAL, end REAL, reason TEXT);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
"""


class Store:
    def __init__(self, data_dir, clock=time.time, disk_free_gb=None):
        self.dir = Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        self.disk_free_gb = disk_free_gb or (lambda: shutil.disk_usage(self.dir).free / 1e9)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.dir / "tracker.db", check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)
        have = {r[1] for r in self.db.execute("PRAGMA table_info(coins)")}
        for col, typ in COIN_TYPES.items():               # new columns are added to an existing database in place
            if col not in have:
                self.db.execute(f"ALTER TABLE coins ADD COLUMN {col} {typ}")
                if col == "peak_m5" and "last_m5" in have:  # best guess so far, so young coins keep their early peak
                    self.db.execute("UPDATE coins SET peak_m5=last_m5")
        self.db.execute("CREATE INDEX IF NOT EXISTS coins_created ON coins(created)")
        self.buf = {}
        self.listeners = []
        if self.meta_get("snaps_seeded") is None:
            # One pass over the done snapshots (a per-coin subquery took minutes on the live DB and stalled the
            # start-up); runs once, also when an earlier start added the column but was stopped mid-seeding.
            counts = self.db.execute("SELECT mint, COUNT(*) FROM checkpoints WHERE kind='dex' AND state=2 "
                                     "GROUP BY mint").fetchall()
            self._many("UPDATE coins SET snaps=? WHERE mint=?", [(n, m) for m, n in counts])
            self.meta_set("snaps_seeded", 1)

    def _many(self, sql, rows):
        """executemany in one transaction; a failure rolls back so the connection isn't left mid-transaction."""
        self.db.execute("BEGIN")
        try:
            self.db.executemany(sql, rows)
            self.db.execute("COMMIT")
        except Exception:
            self.db.execute("ROLLBACK")
            raise

    # ------------------------------------------------------------------ live events (stage 3)
    LIVE_KINDS = ("snapshots", "trades", "candles")           # day-file kinds the live part hears about

    def listen(self, fn):
        """Under the lock: write the day-file buffer out, add fn, and return now. Everything saved before now is in the
        files (or the database); everything after reaches fn(kind, payload), in the order the store saw it."""
        with self.lock:
            self.flush()
            self.listeners.append(fn)
            return self.clock()

    def unlisten(self, fn):
        with self.lock:
            if fn in self.listeners:
                self.listeners.remove(fn)

    def _emit(self, kind, payload):
        for fn in list(self.listeners):
            try:
                fn(kind, payload)
            except Exception:  # noqa: BLE001 -- a listener must never break recording
                pass

    # ------------------------------------------------------------------ coins
    def adopt(self, mint):
        """PumpPortal sent a coin PumpDev had sent first: it's an ordinary coin from now on. True if it changed."""
        with self.lock:
            return self.db.execute("UPDATE coins SET source='live' WHERE mint=? AND source='pumpdev'",
                                   (mint,)).rowcount == 1

    def add_coin(self, row):
        cols = [c for c in COIN_COLS if c in row]
        with self.lock:
            cur = self.db.execute(f"INSERT OR IGNORE INTO coins({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                                  [row[c] for c in cols])
            if cur.rowcount == 1 and self.listeners:
                self._emit("launch", dict(row))
            return cur.rowcount == 1

    def coin(self, mint):
        with self.lock:
            r = self.db.execute("SELECT * FROM coins WHERE mint=?", (mint,)).fetchone()
            return dict(r) if r else None

    def update_coin(self, mint, **fields):
        bad = set(fields) - set(COIN_COLS)
        if bad:
            raise KeyError(f"unknown coin columns {bad}")
        with self.lock:
            self.db.execute(f"UPDATE coins SET {','.join(f'{k}=?' for k in fields)} WHERE mint=?",
                            [*fields.values(), mint])

    def mark_migrated(self, mint, ts):
        """The FIRST migrate event sets the graduation time (a repeat, seen for old tokens, no longer moves it)."""
        with self.lock:
            self.db.execute("UPDATE coins SET migrated=COALESCE(migrated, ?), "
                            "instant=CASE WHEN migrated IS NULL AND ?-created<=? THEN 1 ELSE instant END "
                            "WHERE mint=?", (ts, ts, INSTANT_MIGRATE_S, mint))
            if self.listeners:
                c = self.coin(mint)
                if c is not None and c["migrated"] == ts:
                    self._emit("migrate", c)

    # ------------------------------------------------------------------ checkpoints
    def schedule(self, mint, kind, age_min, due, deadline=None):
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO checkpoints(mint, kind, age_min, due, deadline) VALUES(?,?,?,?,?)",
                            (mint, kind, age_min, due, deadline))

    def take_due(self, kind, now, limit, newest_first=False):
        with self.lock:
            rows = [dict(r) for r in self.db.execute(
                "SELECT mint, kind, age_min, due, deadline FROM checkpoints WHERE kind=? AND state=0 AND due<=? "
                f"ORDER BY due {'DESC' if newest_first else ''} LIMIT ?", (kind, now, limit))]
            self._many("UPDATE checkpoints SET state=1 WHERE mint=? AND kind=? AND age_min=?",
                       [(r["mint"], r["kind"], r["age_min"]) for r in rows])
            return rows

    def drop_stale(self, kind, now, min_late_s, frac):
        """Pending checkpoints later than max(min_late_s, frac x their age) are dropped (state 4)."""
        where = "kind=? AND state=0 AND due < ? - MAX(?, age_min*60*?)"
        args = (kind, now, min_late_s, frac)
        with self.lock:
            gone = self.db.execute(f"SELECT mint, age_min FROM checkpoints WHERE {where}", args).fetchall() \
                if self.listeners else ()
            n = self.db.execute(f"UPDATE checkpoints SET state=4 WHERE {where}", args).rowcount
            for mint, age in gone:
                self._emit("settled", {"mint": mint, "kind": kind, "age": age, "state": 4})
            return n

    def peek_due(self, kind, now):
        with self.lock:
            n, oldest = self.db.execute("SELECT COUNT(*), MIN(due) FROM checkpoints WHERE kind=? AND state=0 AND due<=?",
                                        (kind, now)).fetchone()
            return n, oldest

    def finish(self, mint, kind, age_min, state):
        with self.lock:
            self.db.execute("UPDATE checkpoints SET state=? WHERE mint=? AND kind=? AND age_min=?",
                            (state, mint, kind, age_min))
            if kind in ("trades", "dex") and self.listeners:
                self._emit("settled", {"mint": mint, "kind": kind, "age": age_min, "state": state})

    def skip_rest(self, mint, kind, after_age):
        with self.lock:
            self.db.execute("UPDATE checkpoints SET state=3 WHERE mint=? AND kind=? AND age_min>? AND state=0",
                            (mint, kind, after_age))

    def checkpoint_state(self, mint, kind):
        """The state of a coin's checkpoint of this kind (0 due, 1 taken, 2 done, 3 skipped, 4 dropped, 5 retired),
        the lowest if it has several; None when there's no such row (never scheduled, or already pruned)."""
        with self.lock:
            r = self.db.execute("SELECT MIN(state) FROM checkpoints WHERE mint=? AND kind=?", (mint, kind)).fetchone()
            return r[0] if r else None

    def reschedule(self, mint, kind, age_min, due):
        with self.lock:
            self.db.execute("UPDATE checkpoints SET state=0, due=? WHERE mint=? AND kind=? AND age_min=?",
                            (due, mint, kind, age_min))

    def backlog(self, kinds, now):
        """(count, oldest due) of checkpoints of these kinds that are due but not finished."""
        with self.lock:
            return self.db.execute(
                f"SELECT COUNT(*), MIN(due) FROM checkpoints WHERE kind IN ({','.join('?' * len(kinds))}) "
                "AND state IN (0,1) AND due<=?", (*kinds, now)).fetchone()

    def skip_obsolete(self, kind, ages):
        """After a schedule change: unfinished checkpoints at ages no longer used are retired (state 5)."""
        with self.lock:
            return self.db.execute(f"UPDATE checkpoints SET state=5 WHERE kind=? AND state IN (0,1) AND age_min NOT IN "
                                   f"({','.join('?' * len(ages))})", (kind, *ages)).rowcount

    def requeue_queued(self):
        with self.lock:
            return self.db.execute("UPDATE checkpoints SET state=0 WHERE state=1").rowcount

    def prune(self, before_ts):
        with self.lock:
            return self.db.execute("DELETE FROM checkpoints WHERE state>=2 AND due<?", (before_ts,)).rowcount

    # ------------------------------------------------------------------ wallets, candles, grades, misc
    def wallet_ids(self, addrs):
        uniq = list(dict.fromkeys(addrs))
        ids = {}
        with self.lock:
            self._many("INSERT OR IGNORE INTO wallets(addr) VALUES(?)", [(a,) for a in uniq])
            for i in range(0, len(uniq), 500):
                chunk = uniq[i:i + 500]
                for wid, addr in self.db.execute(
                        f"SELECT id, addr FROM wallets WHERE addr IN ({','.join('?' * len(chunk))})", chunk):
                    ids[addr] = wid
        return [ids[a] for a in addrs]

    def put_candles1m(self, mint, candles):
        blob = zlib.compress(json.dumps(candles, separators=(",", ":")).encode())
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO candles1m(mint, blob) VALUES(?,?)", (mint, blob))

    def get_candles1m(self, mint):
        with self.lock:
            r = self.db.execute("SELECT blob FROM candles1m WHERE mint=?", (mint,)).fetchone()
        return json.loads(zlib.decompress(r[0])) if r else None

    def drop_candles1m(self, mint):
        with self.lock:
            self.db.execute("DELETE FROM candles1m WHERE mint=?", (mint,))

    def put_grade(self, mint, moment, g):
        cols = [c for c in GRADE_COLS if c in g]
        with self.lock:
            self.db.execute(f"INSERT OR REPLACE INTO grades(mint, moment, {','.join(cols)}) "
                            f"VALUES(?,?,{','.join('?' * len(cols))})", [mint, moment, *[g[c] for c in cols]])
            if self.listeners:
                self._emit("grade", {"mint": mint, "moment": moment, **g, "at": self.clock()})

    def add_pair(self, pair, mint, dex):
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO pairs(pair, mint, dex) VALUES(?,?,?)", (pair, mint, dex))

    def add_gap(self, start, end, reason):
        with self.lock:
            self.db.execute("INSERT INTO gaps(start, end, reason) VALUES(?,?,?)", (start, end, reason))

    def meta_get(self, key, default=None):
        with self.lock:
            r = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r[0] if r else default

    def meta_set(self, key, value):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?,?)", (key, str(value)))

    def disk_ok(self):
        return self.disk_free_gb() >= MIN_FREE_GB

    # ------------------------------------------------------------------ day files
    def append(self, kind, obj, ts=None):
        day = datetime.fromtimestamp(ts or self.clock(), timezone.utc).strftime("%Y-%m-%d")
        line = json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n"
        with self.lock:
            self.buf.setdefault(self.dir / kind / f"{day}.jsonl.gz", []).append(line)
            if kind in self.LIVE_KINDS and self.listeners:
                self._emit(kind, obj)

    def flush(self):
        with self.lock:
            items, self.buf = self.buf, {}
            for path, lines in items.items():          # one gzip member per flush; gzip.open reads them all
                path.parent.mkdir(parents=True, exist_ok=True)
                with gzip.open(path, "at", encoding="utf-8") as f:
                    f.writelines(lines)

    def close(self):
        with self.lock:
            self.flush()
            self.db.close()
