"""The bot's memory across restarts: which coins Discord accepted, and when; plus small named values such as the
verify message's id (SQLite)."""
import json
import sqlite3
import threading
from pathlib import Path


class State:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        # the app reads and writes this from a worker thread, not the thread that opened it: allow that, one at a time
        self.db = sqlite3.connect(str(path), timeout=5, check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock:
            self.db.execute("CREATE TABLE IF NOT EXISTS posted(mint TEXT PRIMARY KEY, ts REAL)")
            self.db.execute("CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT)")
            self.db.execute("CREATE TABLE IF NOT EXISTS tracked(message_id TEXT PRIMARY KEY, mint TEXT, channel TEXT, "
                            "posted REAL, ref_px REAL, ref_mc REAL, score INTEGER, band TEXT, hit TEXT DEFAULT '', "
                            "best REAL, last REAL, final REAL, done INTEGER DEFAULT 0, checked REAL DEFAULT 0, "
                            "late INTEGER DEFAULT 0, shown REAL)")
            if "shown" not in {r[1] for r in self.db.execute("PRAGMA table_info(tracked)")}:
                self.db.execute("ALTER TABLE tracked ADD COLUMN shown REAL")   # files made before 23 Oct
            self.db.commit()

    TRACKED_FIELDS = ("hit", "best", "last", "final", "done", "checked", "late", "shown")   # shown: ratio on the post

    def add_tracked(self, message_id, mint, channel, posted, ref_px, ref_mc, score, band):
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO tracked(message_id, mint, channel, posted, ref_px, ref_mc, score, "
                            "band) VALUES(?,?,?,?,?,?,?,?)", (message_id, mint, channel, posted, ref_px, ref_mc, score,
                                                              band))
            self.db.commit()

    def update_tracked(self, message_id, **fields):
        cols = [k for k in fields if k in self.TRACKED_FIELDS]
        if not cols:
            return
        with self.lock:
            self.db.execute(f"UPDATE tracked SET {', '.join(f'{c}=?' for c in cols)} WHERE message_id=?",
                            [fields[c] for c in cols] + [message_id])
            self.db.commit()

    def _rows(self, sql, args=()):
        with self.lock:
            cur = self.db.execute(sql, args)
            names = [d[0] for d in cur.description]
            return [dict(zip(names, r)) for r in cur.fetchall()]

    def active_tracked(self):
        """Posts still inside their 24 h, least recently checked first (a busy round can't starve the same ones)."""
        return self._rows("SELECT * FROM tracked WHERE done=0 ORDER BY checked, posted")

    def all_tracked(self):
        return self._rows("SELECT * FROM tracked ORDER BY posted")

    def get(self, key):
        with self.lock:
            row = self.db.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
            return row[0] if row else None

    def put(self, key, value):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO kv(key, value) VALUES(?, ?)", (key, value))
            self.db.commit()

    def posted_since(self, mint, since_ts):
        with self.lock:
            return self.db.execute("SELECT 1 FROM posted WHERE mint=? AND ts>=?", (mint, since_ts)).fetchone() is not None

    def mark_posted(self, mint, ts):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO posted(mint, ts) VALUES(?, ?)", (mint, ts))
            self.db.commit()

    # Launch bundles live in the kv table ("bundle:<mint>", "bundle_skip:<mint>"): no new tables in the live file.
    def get_bundle(self, mint):
        """A coin's measured launch bundles (they never change), or None."""
        raw = self.get(f"bundle:{mint}")
        try:
            facts = json.loads(raw) if raw else None
        except ValueError:
            return None
        ok = isinstance(facts, dict) and all(isinstance(facts.get(k), (int, float)) and not isinstance(facts.get(k), bool)
                                             for k in ("wallets", "sol", "sol_noncreator", "supply_pct"))
        return facts if ok else None                    # a damaged row is measured again, never shown

    def put_bundle(self, mint, facts, ts):
        self.put(f"bundle:{mint}", json.dumps(dict(facts, measured=ts)))

    def skip_bundled(self, mint, ts):
        """A coin left out of Running now for heavy launch bundles (not a post: no spacing, not in /stats)."""
        self.put(f"bundle_skip:{mint}", str(ts))

    def skipped_since(self, mint, since_ts):
        try:
            return float(self.get(f"bundle_skip:{mint}") or "nan") >= since_ts
        except ValueError:
            return False

    def last_posted(self):
        with self.lock:
            return self.db.execute("SELECT MAX(ts) FROM posted").fetchone()[0]

    def close(self):
        with self.lock:
            self.db.close()
