"""Stage 3: the alert book -- every live alert, written before its outcome is known and never changed afterwards.

Its own SQLite file (data/v1/alerts.db), so the tracker's database needs no upgrade. The database itself enforces the
rules: one alert per coin per try (per freeze); a written alert can't be edited or deleted; only its grade is added,
once. Daily counters say how many rows each try scored, fired on, or couldn't use (not live / too late), so the
scorecard can show alerts against everything that was looked at. Nothing here trades.
"""
import json
import math
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

ALERT_COLS = ("mint", "try_id", "freeze_id", "moment_min", "created", "due_ts", "alert_ts", "score", "threshold",
              "reasons", "row", "ref_price_sol", "ref_mc_usd", "sol_usd")
GRADE_COLS = ("graded_ts", "entry_sol", "peak_x", "runner", "mins_to_10x", "p24_x", "dip", "coarse", "grade_note")

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY,
  mint TEXT NOT NULL, try_id TEXT NOT NULL, freeze_id TEXT NOT NULL, moment_min INTEGER NOT NULL,
  created REAL NOT NULL,         -- the coin's launch
  due_ts REAL NOT NULL,          -- launch + moment: the row's T
  alert_ts REAL NOT NULL,        -- when the alert was written
  score REAL, threshold REAL, reasons TEXT, row TEXT,
  ref_price_sol REAL, ref_mc_usd REAL, sol_usd REAL,
  graded_ts REAL, entry_sol REAL, peak_x REAL, runner INTEGER, mins_to_10x REAL, p24_x REAL, dip REAL, coarse INTEGER,
  grade_note TEXT,
  UNIQUE(mint, try_id, freeze_id));
CREATE INDEX IF NOT EXISTS alerts_ts ON alerts(alert_ts);
CREATE INDEX IF NOT EXISTS alerts_ungraded ON alerts(graded_ts, created);
-- the first alert for a coin + try stays: a later one (even INSERT OR REPLACE, whose delete fires no trigger) is dropped
CREATE TRIGGER IF NOT EXISTS alerts_first_stays BEFORE INSERT ON alerts
  WHEN EXISTS (SELECT 1 FROM alerts WHERE mint = NEW.mint AND try_id = NEW.try_id AND freeze_id = NEW.freeze_id)
  BEGIN SELECT RAISE(IGNORE); END;
CREATE TRIGGER IF NOT EXISTS alerts_never_edited BEFORE UPDATE OF id, {', '.join(ALERT_COLS)} ON alerts
  BEGIN SELECT RAISE(ABORT, 'a written alert is never edited'); END;
CREATE TRIGGER IF NOT EXISTS alerts_graded_once BEFORE UPDATE OF {', '.join(GRADE_COLS)} ON alerts
  WHEN OLD.graded_ts IS NOT NULL BEGIN SELECT RAISE(ABORT, 'an alert is graded once'); END;
CREATE TRIGGER IF NOT EXISTS alerts_grade_has_time BEFORE UPDATE OF {', '.join(GRADE_COLS)} ON alerts
  WHEN NEW.graded_ts IS NULL BEGIN SELECT RAISE(ABORT, 'a grade needs its time (graded_ts)'); END;
CREATE TRIGGER IF NOT EXISTS alerts_never_deleted BEFORE DELETE ON alerts
  BEGIN SELECT RAISE(ABORT, 'alerts are never deleted'); END;
CREATE TABLE IF NOT EXISTS daily(day TEXT, try_id TEXT, kind TEXT, n INTEGER, PRIMARY KEY(day, try_id, kind));
"""


class AlertBook:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)

    @staticmethod
    def day(ts):
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")

    def add(self, a):
        """Write one alert; False when this coin already has an alert for this try (the first one stays). A missing
        required field raises (sqlite3.IntegrityError) -- never a silent "not written"."""
        vals = dict(a)
        vals["reasons"] = json.dumps(list(a.get("reasons") or []), ensure_ascii=False)
        vals["row"] = json.dumps(_clean(a.get("row") or {}), ensure_ascii=False, allow_nan=False)
        with self.lock:
            cur = self.db.execute(f"INSERT INTO alerts({', '.join(ALERT_COLS)}) "
                                  f"VALUES({', '.join('?' * len(ALERT_COLS))})", [vals.get(c) for c in ALERT_COLS])
            return cur.rowcount == 1

    def set_grade(self, alert_id, grade):
        """Add an alert's grade: grade fields only, graded_ts required; the database refuses a second grade."""
        bad = set(grade) - set(GRADE_COLS)
        if bad:
            raise KeyError(f"not grade fields: {sorted(bad)}")
        if grade.get("graded_ts") is None:
            raise ValueError("a grade needs its time (graded_ts)")
        with self.lock:
            self.db.execute(f"UPDATE alerts SET {', '.join(f'{k}=?' for k in grade)} WHERE id=?",
                            [*grade.values(), alert_id])

    def count(self, try_id, kind, n=1, ts=None):
        """Add n to today's counter (kinds: scored, fired, not_live, late)."""
        with self.lock:
            self.db.execute("INSERT INTO daily(day, try_id, kind, n) VALUES(?,?,?,?) "
                            "ON CONFLICT(day, try_id, kind) DO UPDATE SET n = n + excluded.n",
                            (self.day(ts if ts is not None else datetime.now(timezone.utc).timestamp()), try_id, kind, n))

    def count_many(self, counts, ts=None):
        """Many counters at once, in one transaction: {(try_id, kind): n}."""
        day = self.day(ts if ts is not None else datetime.now(timezone.utc).timestamp())
        with self.lock:
            self.db.execute("BEGIN")
            try:
                self.db.executemany("INSERT INTO daily(day, try_id, kind, n) VALUES(?,?,?,?) "
                                    "ON CONFLICT(day, try_id, kind) DO UPDATE SET n = n + excluded.n",
                                    [(day, tid, kind, n) for (tid, kind), n in counts.items()])
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise

    def counts(self, since_day=None):
        with self.lock:
            rows = self.db.execute("SELECT day, try_id, kind, n FROM daily WHERE day >= ?", (since_day or "",)).fetchall()
        return {(r["day"], r["try_id"], r["kind"]): r["n"] for r in rows}

    def written_on(self, day):
        """{try_id: alerts written on this UTC day ("YYYY-MM-DD")}, from the alerts themselves (survives a restart)."""
        start = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
        with self.lock:
            rows = self.db.execute("SELECT try_id, COUNT(*) FROM alerts WHERE alert_ts >= ? AND alert_ts < ? "
                                   "GROUP BY try_id", (start, start + 86400)).fetchall()
        return {r[0]: r[1] for r in rows}

    def recent(self, since_ts=None, limit=500):
        with self.lock:
            rows = self.db.execute("SELECT * FROM alerts WHERE alert_ts >= ? ORDER BY alert_ts DESC, id DESC LIMIT ?",
                                   (since_ts or 0, limit)).fetchall()
        return [_out(r) for r in rows]

    def ungraded(self, launched_before):
        """Alerts still without a grade whose coins launched before this time (the grader passes now - 25.5 h)."""
        with self.lock:
            rows = self.db.execute("SELECT * FROM alerts WHERE graded_ts IS NULL AND created < ? ORDER BY created",
                                   (launched_before,)).fetchall()
        return [_out(r) for r in rows]

    def close(self):
        with self.lock:
            self.db.close()


def _clean(row):
    """A row as plain JSON values: numpy numbers -> Python, NaN / infinity -> null (browsers can't read NaN), anything
    else odd -> its text."""
    out = {}
    for k, v in row.items():
        if hasattr(v, "item") and getattr(v, "ndim", 0) == 0:
            v = v.item()
        if isinstance(v, float) and not math.isfinite(v):
            v = None
        elif v is not None and not isinstance(v, (bool, int, float, str)):
            v = str(v)
        out[str(k)] = v
    return out


def _out(r):
    d = dict(r)
    d["reasons"] = json.loads(d["reasons"] or "[]")
    d["row"] = json.loads(d["row"] or "{}")
    d["age_s"] = round(d["alert_ts"] - d["created"], 1)
    return d
