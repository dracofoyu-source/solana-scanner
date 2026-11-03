"""Facts only Candle has, read straight from the tracker's database (read-only, like the practice trader): when the
tracker saw a coin launch, how many coins its creator launched in 24 h, and copycat names in the last hour. The tracker
is never changed or restarted for this."""
import sqlite3
from pathlib import Path
from urllib.parse import quote

from tracker.config import DB_PATH
from tracker.context import norm


class TrackerDB:
    def __init__(self, path=DB_PATH):
        self.path = Path(path)

    def _ro(self):
        db = sqlite3.connect("file:" + quote(self.path.as_posix(), safe="/:") + "?mode=ro", uri=True, timeout=2)
        db.row_factory = sqlite3.Row
        return db

    def launch(self, mint):
        """(created, creator) of a coin the tracker saw launch; False if it never saw it; None if unreadable."""
        if not self.path.exists():
            return None
        try:
            db = self._ro()
            try:
                c = db.execute("SELECT created, creator FROM coins WHERE mint=?", (mint,)).fetchone()
            finally:
                db.close()
        except sqlite3.Error:
            return None
        if c is None or c["created"] is None:
            return False
        try:
            return float(c["created"]), c["creator"]
        except (TypeError, ValueError):
            return None                                 # an odd row: unreadable, not "never seen"

    def initial_buy(self, mint):
        """Tokens the creator bought at launch (the new-coin feed's initialBuy); None when unknown or unreadable."""
        if not self.path.exists():
            return None
        try:
            db = self._ro()
            try:
                c = db.execute("SELECT initial_buy FROM coins WHERE mint=?", (mint,)).fetchone()
            finally:
                db.close()
        except sqlite3.Error:
            return None
        try:
            return float(c["initial_buy"]) if c is not None and c["initial_buy"] is not None else None
        except (TypeError, ValueError):
            return None

    def graduated(self, mints):
        """The coins of `mints` the tracker saw graduate (a set; empty when the database can't be read)."""
        if not mints or not self.path.exists():
            return set()
        try:
            db = self._ro()
            try:
                return {m for (m,) in db.execute("SELECT mint FROM coins WHERE migrated IS NOT NULL AND mint IN "
                                                 f"({','.join('?' * len(mints))})", list(mints))}
            finally:
                db.close()
        except sqlite3.Error:
            return set()

    def facts(self, mint, now):
        """{"seen": False} for a coin the tracker never saw; None when the database can't be read."""
        if not self.path.exists():
            return None
        try:
            db = self._ro()
            try:
                c = db.execute("SELECT created, creator, name, symbol, migrated FROM coins WHERE mint=?",
                               (mint,)).fetchone()
                if c is None:
                    return {"seen": False}
                launches = db.execute("SELECT COUNT(*) FROM coins WHERE creator=? AND created>? AND created<=?",
                                      (c["creator"], now - 86400, now)).fetchone()[0] if c["creator"] else None
                keys = {norm(c["name"]), norm(c["symbol"])} - {""}
                same = sum(1 for m, n, s in db.execute("SELECT mint, name, symbol FROM coins WHERE created>? AND "
                                                       "created<=?", (now - 3600, now))
                           if m != mint and keys & {norm(n), norm(s)})
            finally:
                db.close()
        except sqlite3.Error:
            return None
        return {"seen": True, "created": c["created"], "graduated_at": c["migrated"],
                "creator_launches_24h": launches, "same_name_1h": same}
