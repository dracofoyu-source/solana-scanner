"""Everything the bot writes. Embeds are plain dicts {"title", "fields": [(name, value)], "footer"} so they can be tested
without Discord. Rules (spec §2): every post carries its honest label, and no text names or links another brand."""
import math
import re
import time

LABEL_RUNNING = "Already moving -- not a prediction. Not financial advice."
LABEL_SCAN = "Information, not a prediction. Not financial advice."
NOTICE_USE_SCAN = "Please post coin addresses in #coin-scan"
NOTE_SCAN_LIMIT = "Easy -- 5 scans a minute. Try again shortly."
NOT_FOUND = "Not a coin I can find (it may be a wallet address, or too new for price data yet)."
BANNED_WORDS = ("gmgn", "pump.fun", "dexscreener", "kyberswap", "honeypot", "http")

HONEYPOT_NOTE = ("⚠️ **Don't post in this channel.**\n"
                 "It's a trap for spam bots: anyone who posts here is removed from the server automatically.")
VERIFY_MESSAGE = ("**Welcome to Candled!**\n"
                  "Please read the rules, then press the ✅ below to verify yourself. Verifying unlocks the "
                  "server's channels.\n"
                  "(Changed your mind? Remove your ✅ and the access is taken away again.)")
PIN_BASIC = ("**Running now -- what this channel is**\n"
             "Coins that are ALREADY rising fast (the biggest 1-hour rise among today's busy new coins), posted once each "
             "as they appear. They are not predictions: by the time a coin is here it has already moved, and most "
             "memecoins fall back. Callouts will only appear here after an idea passes Candle's honest tests. "
             "Not financial advice.")
PIN_PREMIUM = ("**Premium -- what this channel is**\n"
               "No proven callouts yet. The tracker's honest tests start ~23 Oct; we only post callouts that passed them, "
               "with their real test record, losses included. Not financial advice.")


_URL = re.compile(r"(https?://\S+|www\.\S+|\S+\.(com|xyz|io|net|org|gg|app|fun|wtf|me|co)\b\S*)", re.I)
_MARKUP = re.compile(r"[\[\]()*_`~|>#@<\\\r\n\t]")


def clean_name(s, cap=32, fallback="Unnamed coin"):
    """Coin names and tickers are chosen by anonymous launchers: strip links, other brands' names, Discord markdown
    and mentions, and cap the length, so a name can never carry a scam link or break the brand rule."""
    s = _URL.sub(" ", str(s or ""))
    for w in BANNED_WORDS:
        s = re.sub(re.escape(w), " ", s, flags=re.I)
    s = re.sub(r"\s+", " ", _MARKUP.sub(" ", s)).strip()
    return s[:cap].strip() or fallback


def _num(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def money(x):
    x = _num(x)
    if x is None:
        return "n/a"
    for unit, size in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if abs(x) >= size:
            return f"${x / size:.1f}{unit}"
    return f"${x:,.0f}"


def pct(x):
    x = _num(x)
    return "n/a" if x is None else f"{x:+,.0f}%"


def age(minutes):
    m = _num(minutes)
    if m is None:
        return "n/a"
    if m < 60:
        return f"{int(m)} min"
    if m < 48 * 60:
        return f"{m / 60:.1f} h"
    return f"{m / 1440:.1f} days"


def _yes(v):
    return "yes" if v else "no"


def running_post(coin):
    name, sym = clean_name(coin.get("name")), clean_name(coin.get("symbol"), cap=10, fallback="?")
    return {"title": f"Running now: {name} (${sym})",
            "fields": [("Contract address", coin["mint"]), ("1h change", pct(coin.get("change_h1"))),
                       ("Market cap", money(coin.get("mc"))), ("1h volume", money(coin.get("vol_h1"))),
                       ("Age", age(coin.get("age_min"))), ("Graduated", _yes(coin.get("graduated")))],
            "footer": LABEL_RUNNING}


def scan_reply(mint, tracker, dex, notes, now=None):
    """tracker: the tracker's /api/coin answer (or None); dex: the best DexScreener pair, compacted, plus name/symbol
    (or None); notes: plain lines. Never shows grades or 'ran' outcomes -- a scan is information, not a scorecard."""
    now = now or time.time()
    t = tracker if tracker and tracker.get("known") else {}
    d = dex or {}
    name = clean_name(d.get("name") or t.get("name"), fallback="Unknown coin")
    sym = clean_name(d.get("symbol") or t.get("symbol"), cap=10, fallback="") or None
    created = t.get("created") or ((_num(d.get("pc")) or 0) / 1000 or None)
    fields = [("Contract address", mint)]
    if d:
        fields += [("Market cap", money(d.get("mc") or d.get("fdv"))), ("Liquidity", money(d.get("liq"))),
                   ("1h volume", money((d.get("vol") or {}).get("h1"))), ("5m change", pct((d.get("chg") or {}).get("m5"))),
                   ("1h change", pct((d.get("chg") or {}).get("h1"))),
                   ("Socials", str(len(d["soc"])) if isinstance(d.get("soc"), list) else "n/a"),
                   ("Website", _yes((_num(d.get("web")) or 0) > 0))]
    if created:
        fields.append(("Age", age((now - created) / 60)))
    fields.append(("Tracker", "saw it launch" if t else "not seen by the tracker"))
    if t:
        grad, born = _num(t.get("graduated_at")), _num(t.get("created"))
        fields.append(("Graduated", f"yes, {age((grad - born) / 60)} after launch" if grad and born else "no"))
        fields.append(("Activity", f"peak {int(_num(t.get('peak_m5')) or 0)} trades / 5 min, "
                                   f"{int(_num(t.get('last_h1')) or 0)} in the last hour"))
    if notes:
        fields.append(("Notes", "\n".join(notes)))
    return {"title": f"{name} (${sym})" if sym else name, "fields": fields, "footer": LABEL_SCAN}
