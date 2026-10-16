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
            self.db.commit()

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
