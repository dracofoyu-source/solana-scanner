"""The Discord bot's posts, read only (sqlite mode=ro): never writes the bot's memory."""
import sqlite3

DISCORD_EPOCH_MS = 1420070400000


def post_time(message_id, recorded):
    """When Discord published the message (the time inside its id), never earlier than the bot's record: the bot
    stamps the moment it started preparing the post, ~1 s (up to ~12 s) before it went out (RULES.md 7.3)."""
    try:
        t = ((int(message_id) >> 22) + DISCORD_EPOCH_MS) / 1000
    except (TypeError, ValueError):
        return recorded
    return max(t, recorded)


def read_posts(path, channel, since):
    """Posts in `channel` the bot recorded at or after `since`, oldest first, each with its Discord post time; None if
    the database can't be read right now."""
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2)
        try:
            rows = db.execute("SELECT message_id, mint, posted FROM tracked WHERE channel=? AND posted>=? "
                              "ORDER BY posted", (str(channel), since)).fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return None
    return [{"message_id": m, "mint": mint, "posted": post_time(m, float(t))} for m, mint, t in rows]
