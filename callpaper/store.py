"""paper.db: the test's whole record. Trades are saved after every change, so a restart picks up where it stopped."""
import json
import sqlite3
from collections import Counter
from pathlib import Path


class Store:
    def __init__(self, home):
        self.home = Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        # WAL + a long wait: a reader (a report, the sqlite3 shell) never makes a write fail and stop the program
        self.db = sqlite3.connect(str(self.home / "paper.db"), timeout=30)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(
            "CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);"
            "CREATE TABLE IF NOT EXISTS trades(id INTEGER PRIMARY KEY AUTOINCREMENT, message_id TEXT UNIQUE, mint TEXT,"
            " data TEXT);"
            "CREATE TABLE IF NOT EXISTS misses(message_id TEXT PRIMARY KEY, mint TEXT, posted REAL, reason TEXT, ts REAL);"
            "CREATE TABLE IF NOT EXISTS quotes(ts REAL, trade_id INTEGER, kind TEXT, mint TEXT, out TEXT);"
            "CREATE TABLE IF NOT EXISTS balances(ts REAL, rule TEXT, lamports INTEGER);")
        self.db.commit()

    def meta(self):
        return {k: json.loads(v) for k, v in self.db.execute("SELECT key, value FROM meta")}

    def set_meta(self, **kv):
        self.db.executemany("INSERT OR REPLACE INTO meta(key, value) VALUES(?,?)",
                            [(k, json.dumps(v)) for k, v in kv.items()])
        self.db.commit()

    def save_trade(self, t):
        if t.get("id") is None:
            cur = self.db.execute("INSERT INTO trades(message_id, mint, data) VALUES(?,?,?)",
                                  (t["message_id"], t["mint"], "{}"))
            t["id"] = cur.lastrowid
        self.db.execute("UPDATE trades SET data=? WHERE id=?", (json.dumps(t), t["id"]))
        self.db.commit()

    def trades(self):
        return [json.loads(d) for (d,) in self.db.execute("SELECT data FROM trades ORDER BY id")]

    def add_miss(self, p, reason, ts):
        self.db.execute("INSERT OR IGNORE INTO misses(message_id, mint, posted, reason, ts) VALUES(?,?,?,?,?)",
                        (p["message_id"], p["mint"], p["posted"], reason, ts))
        self.db.commit()

    def misses(self):
        return Counter(r for (r,) in self.db.execute("SELECT reason FROM misses"))

    def miss_ids(self):
        return {m for (m,) in self.db.execute("SELECT message_id FROM misses")}

    def log_quote(self, ts, trade_id, kind, mint, out):
        self.db.execute("INSERT INTO quotes(ts, trade_id, kind, mint, out) VALUES(?,?,?,?,?)",
                        (ts, trade_id, kind, mint, None if out is None else str(out)))
        self.db.commit()

    def log_balance(self, ts, rule, lamports):
        self.db.execute("INSERT INTO balances(ts, rule, lamports) VALUES(?,?,?)", (ts, rule, int(lamports)))
        self.db.commit()
