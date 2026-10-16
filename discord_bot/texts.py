"""Everything the bot writes. Embeds are plain dicts {"title", "fields": [(name, value)], "footer"} so they can be tested
without Discord. Rules (spec §2): every post carries its honest label, and no text names or links another brand."""
import math
import re
import time

LABEL_RUNNING = "Already moving -- not a prediction. Not financial advice. No auto-trading."
LABEL_SCAN = "Information, not a prediction. Not financial advice."
DESC_SCORE = "Screen score of today's public numbers -- not a forecast, not proof of safety."
NO_FLAGS = "None found by this screen (that doesn't mean none exist)."
NOTE_TRADES = "*Trade counts, not proof of separate people.*"
NOTE_WALLETS = "*Wallet checks can't prove holders are separate people or rule out a rug.*"
NOTICE_USE_SCAN = "Please post coin addresses in #coin-scan"
NOTE_SCAN_LIMIT = "Easy -- 5 scans a minute. Try again shortly."
NOT_FOUND = "Not a coin I can find (it may be a wallet address, or too new for price data yet)."
BANNED_WORDS = ("gmgn", "pump.fun", "dexscreener", "kyberswap", "honeypot", "http")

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


def price(x):
    """Memecoin prices are tiny: show 4 significant digits ($0.00004724), normal prices with cents ($1.50)."""
    x = _num(x)
    if x is None or x <= 0:
        return "n/a"
    if x >= 1:
        return f"${x:,.2f}"
    return f"${x:.{min(12, -math.floor(math.log10(x)) + 3)}f}"


def _cap(text, limit=1024):
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _bullets(lines, empty):
    return _cap("\n".join(f"• {x}" for x in lines)) if lines else empty


def coin_card(kind, mint, c):
    """kind "post" (Running now) or "scan" (#coin-scan reply); c: the facts gathered by cards.build. Every part says
    what it can't prove; nothing names another brand or carries a link."""
    d, n, s, sc, facts, tr = c["d"], c["n"], c["safety"], c["score"], c["facts"], c.get("tracker") or {}
    name = clean_name((d or {}).get("name") or tr.get("name"), fallback="Unknown coin")
    sym = clean_name((d or {}).get("symbol") or tr.get("symbol"), cap=10, fallback="") or None
    title = f"{name} (${sym})" if sym else name
    if kind == "post":
        title = f"Running now: {title}"
    if d:
        title += (f" | {sc['emoji']} score pending (no safety data)" if sc["total"] is None
                  else f" | {sc['emoji']} {sc['label']} {sc['total']}/100")
    fields = [("Contract address", mint)]
    if d:
        liq = f"Liq {money(n['liq'])}" + (f" ({n['liq_share']:.1f}% of MC)" if n["liq_share"] is not None else "")
        fields.append(("Market", f"MC {money(n['mc'])} | {liq}\nPrice {price(d.get('px'))} | Age {age(c['age_min'])}"))
        lines = []
        for w in ("m5", "h1"):
            t = ((d.get("tx") or {}).get(w)) or {}
            b, sl = _num(t.get("buys")), _num(t.get("sells"))
            share = f" ({b / (b + sl) * 100:.0f}% buys)" if b is not None and sl is not None and b + sl else ""
            vol = money(((d.get("vol") or {}).get(w)))
            lines.append(f"{w[1:]}{w[0]}: {b or 0:,.0f} buys / {sl or 0:,.0f} sells{share} | {vol} vol"
                         if b is not None and sl is not None else f"{w[1:]}{w[0]}: n/a")
        chg = d.get("chg") or {}
        lines.append(f"Price: 5m {pct(chg.get('m5'))} | 1h {pct(chg.get('h1'))} | 24h {pct(chg.get('h24'))}")
        fields.append(("Buying pressure", "\n".join(lines + [NOTE_TRADES])))
        fields.append(("Why it's here" if kind == "post" else "What stands out",
                       _bullets(sc["reasons"], "Nothing on this screen earned points.")))
    if s:
        lp = _num(s.get("lp_locked_pct"))
        lock = ("On the launch curve (no pool to lock yet)" if s.get("on_curve")
                else f"Liquidity locked/burned: {lp:.0f}%" if lp is not None else "Liquidity lock: n/a")
        top1, top10 = _num(s.get("top1")), _num(s.get("top10"))
        holders = f"{s['holders']:,}" if isinstance(s.get("holders"), int) else "n/a"
        creator = _num(s.get("creator_pct"))
        fields.append(("Safety check", "\n".join([
            f"Mint authority {'off ✅' if s.get('mint_off') else 'ON ⚠️'} | "
            f"Freeze authority {'off ✅' if s.get('freeze_off') else 'ON ⚠️'}", lock,
            f"Top-1 / top-10 wallets: {top1:.1f}% / {top10:.1f}% (pools left out)" if top1 is not None and top10
            is not None else "Top wallets: n/a",
            f"Holders: {holders} | Linked-wallet flags: {s.get('linked') if s.get('linked') is not None else 'n/a'} | "
            f"Creator holds: {f'{creator:.1f}%' if creator is not None else 'n/a'}", NOTE_WALLETS])))
    elif d:
        fields.append(("Safety check", "No safety report for this coin yet (score is partial)."
                       if c["safety_status"] == "missing" else "Safety data unavailable right now (score is partial)."))
    if d:
        fields.append(("Risk flags", _bullets(c["flags"], NO_FLAGS)))
    if facts is None:
        fields.append(("Candle tracker", "Tracker data unavailable right now."))
    elif not facts.get("seen"):
        fields.append(("Candle tracker", "Not seen launching by the tracker."))
    else:
        parts = [f"Saw it launch {age((c['now'] - facts['created']) / 60)} ago"]
        if facts.get("graduated_at"):
            parts.append(f"graduated {age((facts['graduated_at'] - facts['created']) / 60)} after launch")
        if isinstance(facts.get("creator_launches_24h"), int):
            parts.append(f"creator launched {facts['creator_launches_24h']} coins in 24 h")
        same = facts.get("same_name_1h")
        parts.append(f"{same} other coins used this name in the last hour" if same else "no copycat names this hour")
        if tr.get("peak_m5"):
            parts.append(f"peak {int(_num(tr['peak_m5']) or 0)} trades / 5 min")
        fields.append(("Candle tracker", " | ".join(parts)))
    if d:
        fields.append(("Score breakdown", f"Momentum {sc['momentum']}/40 | Market {sc['market']}/25 | "
                       + (f"Safety {sc['safety']}/35" if sc["safety"] is not None else "Safety n/a")))
        if c["impact"] is not None:
            fields.append(("Buy size", "A $100 buy moves the price about "
                           + ("under 0.1%" if c["impact"] < 0.1 else f"{c['impact']:.1f}%")))
    if kind == "post" and d:
        fields.append(("Result tracking", f"Reference price {price(d.get('px'))} (MC {money(n['mc'])}). Replies "
                       "below report 2x/3x/5x/10x, a -50% drop and the 24 h result. /stats shows the whole record, "
                       "losses included."))
    if kind == "scan" and d:
        soc = d.get("soc")
        fields.append(("Socials", f"{len(soc) if isinstance(soc, list) else 'n/a'} listed | website "
                       f"{_yes((_num(d.get('web')) or 0) > 0)} (links not shown)"))
    if c.get("notes"):
        fields.append(("Notes", _cap("\n".join(c["notes"]))))
    return {"title": title[:256], "description": DESC_SCORE if d else "", "color": sc["color"] if d else None,
            "fields": fields, "footer": LABEL_RUNNING if kind == "post" else LABEL_SCAN}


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
