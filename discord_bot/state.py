"""The bot's memory across restarts: which coins Discord accepted, and when; plus small named values such as the
verify message's id (SQLite)."""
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
                            "late INTEGER DEFAULT 0)")
            self.db.commit()

    TRACKED_FIELDS = ("hit", "best", "last", "final", "done", "checked", "late")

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

    def last_posted(self):
        with self.lock:
            return self.db.execute("SELECT MAX(ts) FROM posted").fetchone()[0]

    def close(self):
        with self.lock:
            self.db.close()
