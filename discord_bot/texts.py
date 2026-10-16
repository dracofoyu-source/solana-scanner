"""Everything the bot writes. Embeds are plain dicts {"title", "fields": [(name, value)], "footer"} so they can be tested
without Discord. Rules (spec §2): every post carries its honest label, and no text names or links another brand."""
import math
import time

LABEL_RUNNING = "Already moving -- not a prediction. Not financial advice."
LABEL_SCAN = "Information, not a prediction. Not financial advice."
NOTICE_USE_SCAN = "Please post coin addresses in #coin-scan"
NOTE_SCAN_LIMIT = "Easy -- 5 scans a minute. Try again shortly."
NOT_FOUND = "Not a coin I can find (it may be a wallet address, or too new for price data yet)."
BANNED_WORDS = ("gmgn", "pump.fun", "dexscreener", "kyberswap", "honeypot", "http")

PIN_BASIC = ("**#basic -- what this channel is**\n"
             "Coins that are ALREADY rising fast (the biggest 1-hour rise among today's busy new coins), posted once each "
             "as they appear. They are not predictions: by the time a coin is here it has already moved, and most "
             "memecoins fall back. Callouts will only appear here after an idea passes Candle's honest tests. "
             "Not financial advice.")
PIN_PREMIUM = ("**#premium -- what this channel is**\n"
               "No proven callouts yet. The tracker's honest tests start ~23 Oct; we only post callouts that passed them, "
               "with their real test record, losses included. Not financial advice.")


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
    name, sym = coin.get("name") or "Unknown", coin.get("symbol") or "?"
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
    name = d.get("name") or t.get("name") or "Unknown coin"
    sym = d.get("symbol") or t.get("symbol")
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
    if notes:
        fields.append(("Notes", "\n".join(notes)))
    return {"title": f"{name} (${sym})" if sym else name, "fields": fields, "footer": LABEL_SCAN}
