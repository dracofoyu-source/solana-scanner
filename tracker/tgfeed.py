"""Records GMGN's Telegram calls on Solana (owner 17 Oct: record them so later lab rounds can test them as clues).

One request every TG_EVERY_S to GMGN's public list of the latest Telegram channel messages that name a coin (no
sign-in); every new one becomes a line in the "tgcalls" day files: the coin, the channel (members, win rate, featured),
the message's time and when the tracker SAW it, its text. Nothing is scored here. Blind windows -> gaps table
(reason "tg").

`mcap` is GMGN's number for the message, saved as given: its unit is not known yet (0.3-103 on 18 Oct, not dollars;
it differs between calls of one coin, so it is per call). `price` is the coin's price when the answer arrived (the same
for every call of the coin), kept so the unit can be worked out later.
"""
from tracker.config import TG_BACKOFF_S, TG_EVERY_S, TG_RETRY_S, TG_URL
from tracker.gmgnfeed import GmgnFeed
from tracker.xfeed import TEXT_MAX, _num, _s

PARAMS = [("limit", "30"), ("chain", "sol"), ("from_app", "gmgn"), ("os", "web"), ("app_lang", "en-US")]


def key_of(x):
    """channel + message."""
    ch, msg = x.get("channel_id"), x.get("message_id")
    return f"{ch}:{msg}" if ch is not None and msg is not None else None


def saved_key_of(r):
    return f"{r['channel_id']}:{r['msg_id']}" if r.get("channel_id") is not None and r.get("msg_id") is not None \
        else None


def ts_of(x):
    return _num(x.get("message_send_at"))


def row_of(x, seen):
    """The saved line for one call that names a Solana coin, or None (another chain, or no coin address)."""
    if x.get("chain") not in (None, "", "sol") or not x.get("token_address"):
        return None                     # the list is asked for Solana only; a missing chain is taken as Solana
    text = x.get("content") if isinstance(x.get("content"), str) else ""
    return {"mint": _s(x["token_address"]), "ts": ts_of(x), "seen": seen, "channel_id": _s(x.get("channel_id")),
            "msg_id": _s(x.get("message_id")), "channel": _s(x.get("channel_username")),
            "channel_name": _s(x.get("channel_name")), "members": _num(x.get("channel_members_count")),
            "win_rate": _num(x.get("channel_win_rate")), "featured": _num(x.get("featured")),
            "symbol": _s(x.get("symbol")), "mcap": _num(x.get("mcap")), "price": _num(x.get("price")),
            "text": _s(text[:TEXT_MAX])}


class TgFeed(GmgnFeed):
    NAME, KIND, REASON, URL, PARAMS = "tgfeed", "tgcalls", "tg", TG_URL, PARAMS
    EVERY_S, BACKOFF_S, RETRY_S = TG_EVERY_S, TG_BACKOFF_S, TG_RETRY_S
    key, saved_key, when = staticmethod(key_of), staticmethod(saved_key_of), staticmethod(ts_of)

    def row(self, x, seen, page):
        return row_of(x, seen)
