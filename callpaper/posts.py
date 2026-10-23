"""The Discord bot's posts, read only (sqlite mode=ro): never writes the bot's memory."""
import sqlite3


def read_posts(path, channel, since):
    """Posts in `channel` at or after `since`, oldest first; None if the database can't be read right now."""
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2)
        try:
            rows = db.execute("SELECT message_id, mint, posted FROM tracked WHERE channel=? AND posted>=? "
                              "ORDER BY posted", (str(channel), since)).fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return None
    return [{"message_id": m, "mint": mint, "posted": float(t)} for m, mint, t in rows]
