"""Records GMGN's smart-money trades on Solana (owner 17 Oct: record them so later lab rounds can test them as clues).

One request every SMART_EVERY_S to GMGN's public list of the latest trades by wallets it tags as smart (no sign-in);
every new trade becomes a line in the "smartbuys" day files: the coin, buy or sell, its size, the wallet and its tags,
the trade's time and when the tracker SAW it. Nothing is scored here. Blind windows -> gaps table (reason "smart").

One swap can come as several rows (USD -> SOL -> PUMP -> coin, same transaction, wallet and side): each leg is its own
line (the key includes the coin and amount), and `legs` says how many the answer had (half the trades on 18 Oct had
2). `sol` is the quote amount: SOL in a plain trade, but when legs > 1 it can be another leg's token (or USDC) -- use
`usd` there.
"""
from tracker.config import SMART_BACKOFF_S, SMART_EVERY_S, SMART_RETRY_S, SMART_URL
from tracker.gmgnfeed import GmgnFeed
from tracker.xfeed import _num, _s

PARAMS = [("limit", "100"), ("from_app", "gmgn"), ("os", "web"), ("app_lang", "en-US")]


def _leg(x):
    return x.get("transaction_hash"), x.get("maker"), x.get("side")


def key_of(x):
    """transaction + wallet + side + coin + amount (one swap's legs differ by coin, or by amount on a split route)."""
    tx, maker, side = _leg(x)
    coin = x.get("base_address")
    return f"{tx}|{maker}|{side}|{coin}|{_num(x.get('base_amount'))}" if tx and maker and side and coin else None


def saved_key_of(r):
    if not (r.get("tx") and r.get("wallet")):
        return None
    return f"{r['tx']}|{r['wallet']}|{r.get('side')}|{r.get('mint')}|{r.get('tokens')}"


def ts_of(x):
    return _num(x.get("timestamp"))


def row_of(x, seen, page=()):
    """The saved line for one smart-money trade (None: no coin)."""
    if not x.get("base_address"):
        return None
    tok = x.get("base_token") if isinstance(x.get("base_token"), dict) else {}
    who = x.get("maker_info") if isinstance(x.get("maker_info"), dict) else {}
    tags = who.get("tags") if isinstance(who.get("tags"), list) else []
    legs = sum(1 for y in page if isinstance(y, dict) and _leg(y) == _leg(x)) or 1
    oc = x.get("is_open_or_close")
    return {"mint": _s(x["base_address"]), "ts": ts_of(x), "seen": seen, "side": _s(x.get("side")),
            "usd": _num(x.get("amount_usd")), "sol": _num(x.get("quote_amount")), "tokens": _num(x.get("base_amount")),
            "price_usd": _num(x.get("price_usd")), "wallet": _s(x.get("maker")), "tags": [_s(t) for t in tags],
            "launchpad": _s(tok.get("launchpad")), "open_close": oc if isinstance(oc, int) else None,
            "legs": legs, "tx": _s(x.get("transaction_hash"))}


class SmartFeed(GmgnFeed):
    NAME, KIND, REASON, URL, PARAMS = "smartfeed", "smartbuys", "smart", SMART_URL, PARAMS
    EVERY_S, BACKOFF_S, RETRY_S = SMART_EVERY_S, SMART_BACKOFF_S, SMART_RETRY_S
    PRIME_S = 3600                     # ~80 trades a minute: the last hour is plenty (a page covers ~2 min)
    key, saved_key, when = staticmethod(key_of), staticmethod(saved_key_of), staticmethod(ts_of)

    def row(self, x, seen, page):
        return row_of(x, seen, page)
