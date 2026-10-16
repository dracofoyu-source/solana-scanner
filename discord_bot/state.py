"""The bot's memory across restarts: which coins Discord accepted, and when (SQLite)."""
import sqlite3
from pathlib import Path


class State:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), timeout=5)
        self.db.execute("CREATE TABLE IF NOT EXISTS posted(mint TEXT PRIMARY KEY, ts REAL)")
        self.db.commit()

    def posted_since(self, mint, since_ts):
        return self.db.execute("SELECT 1 FROM posted WHERE mint=? AND ts>=?", (mint, since_ts)).fetchone() is not None

    def mark_posted(self, mint, ts):
        self.db.execute("INSERT OR REPLACE INTO posted(mint, ts) VALUES(?, ?)", (mint, ts))
        self.db.commit()

    def last_posted(self):
        return self.db.execute("SELECT MAX(ts) FROM posted").fetchone()[0]

    def close(self):
        self.db.close()
