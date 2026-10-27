"""Everything the bot writes. Embeds are plain dicts {"title", "fields": [(name, value)], "footer"} so they can be tested
without Discord. Rules (spec §2): every post carries its honest label, and no text names or links another brand."""
import math
import re

LABEL_RUNNING = "Already moving -- not a prediction. Not financial advice. No auto-trading."
LABEL_SCAN = "Information, not a prediction. Not financial advice."
DESC_SCORE = "Screen score of today's public numbers -- not a forecast, not proof of safety."   # before 20 Oct
DESC_RATING = ("Rating from 1 h trading volume vs market cap: calm volume (Good) dumped less often on past callouts than "
               "frantic volume (Weak) -- not a forecast, not proof of safety.")
LABEL_POST = "Guess = how past posts like this went, not a promise. Not financial advice."
LABEL_NO_GUESS = "Not financial advice."                    # a post card without a guess line (no price to track)
MAX_CARD_FLAGS = 4
NO_FLAGS = "None found by this screen (that doesn't mean none exist)."
NOTE_TRADES = "*Trade counts, not proof of separate people.*"
NOTE_WALLETS = "*Wallet checks can't prove holders are separate people or rule out a rug.*"
NOTICE_USE_SCAN = "Please post coin addresses in #coin-scan"
NOTE_SCAN_LIMIT = "Easy -- 5 scans a minute. Try again shortly."
NOT_FOUND = "Not a coin I can find (it may be a wallet address, or too new for market data yet)."
BANNED_WORDS = ("gmgn", "pump.fun", "dexscreener", "kyberswap", "honeypot", "http", "rugcheck")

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


def plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def _switch(off):
    """A safety switch: off (good), ON (warning), or n/a when the report didn't say."""
    return "off ✅" if off is True else "ON ⚠️" if off is False else "n/a"


def _cap(text, limit=1024):
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _bullets(lines, empty):
    return _cap("\n".join(f"• {x}" for x in lines)) if lines else empty


def _best(best):
    """", best 2.4x" once the coin was seen at 2x or more (the milestones the replies used to announce)."""
    b = _num(best)
    return f", best {b:.1f}x" if b is not None and b >= 2 else ""


def mc_now(ref_mc, ratio, best=None):
    """The MC part of a followed post's first line (owner, 23 Oct: "instead of it spamming and showing down 50% make
    it show the mc change beside the original post"): "MC $33.0K → $16.5K (-50%)", market cap at the post -> now.
    The supply is fixed, so MC moves exactly with price; no price anywhere (owner, 16 Oct). Never contains " · ":
    with_mc_line swaps this part again at the next edit."""
    mc, change = _num(ref_mc), pct((ratio - 1) * 100)
    if not mc or mc <= 0:
        return f"MC {change} since this post"
    return f"MC {money(mc)} → {money(mc * ratio)} ({change}{_best(best)})"


def mc_day(ref_mc, last, best=None, fresh=True, late=False):
    """The post's last edit, at 24 h. A price seen after the 24 h window (bot off) is not the result: the last one
    seen in time is, and the line says so -- the public record must not claim what the bot didn't see."""
    mc = _num(ref_mc)
    known = bool(mc and mc > 0)
    head = f"MC {money(mc)} → " if known else "MC "
    if last is None:
        return head + ("unknown at 24 h (bot offline)" if late else "no market data at 24 h")
    change, at24 = pct((last - 1) * 100), " at 24 h" if fresh and not late else ""
    notes = _best(best) + ("" if at24 else ", last seen") + ("; bot offline at 24 h" if late else "")
    if known:
        return f"{head}{money(mc * last)}{at24} ({change}{notes})"
    return f"MC {change}{at24}" + (f" ({notes[2:]})" if notes else "")


def bold(text):
    """Discord bold (owner, 26 Oct: "Can you bold the MC and Guess"); a line that's already bold stays as it is."""
    return text if text.startswith("**") and text.endswith("**") else f"**{text}**"


def with_mc_line(desc, line):
    """A post's card text with the market cap at the start of its first line ("**MC $33.0K** · Liq $8.3K · Age 20 min")
    swapped for `line`, bold; the rest of that line stays. Posts from before the bold (plain "MC ...") turn bold at
    their next edit. A card without such a line (older posts) gets it on top."""
    desc = desc or ""
    first, _, rest = desc.partition("\n")
    if first.startswith(("MC ", "**MC ")):
        return " · ".join([bold(line)] + first.split(" · ")[1:]) + ("\n" + rest if rest else "")
    return bold(line) + ("\n" + desc if desc else "")


STATS_DESC = ("Every post counts, losses included. Shares are of posts whose 24 h is over. Market caps are checked every "
              "5 minutes, so short spikes between checks are missed.")
BAND_NAMES = {"good": "Good (calm 1h volume vs MC, 24 Oct on)", "ok": "OK (24 Oct on)",
              "weak": "Weak (frantic 1h volume vs MC, 24 Oct on)",       # cut points: self-tuned within limits
              "Strong": "rating 10 Strong (1-10, 20-24 Oct)", "Good": "rating 8-9 Good (1-10, 20-24 Oct)",
              "OK": "rating 4-7 OK (1-10, 20-24 Oct)", "Weak": "rating 1-3 Weak (1-10, 20-24 Oct)",
              "STRONG": "STRONG (75+, old score before 20 Oct)", "MIXED": "MIXED (50-74, old score)",
              "WEAK": "WEAK (under 50, old score)", "PARTIAL": "PARTIAL (no safety data / no rating)"}


def _stats_lines(b):
    head = f"{b['posts']} posts ({b['finished']} finished, {b['open']} still inside their first 24 h)"
    if not b["finished"]:
        return head + "\nNo finished posts yet."
    lines = [head, f"Reached 2x: {b['x2']}% | 5x: {b['x5']}% | 10x: {b['x10']}%",
             f"Fell 50%: {b['drop50']}% | Median 24 h result: {pct(b['median'])} (of {b['with_price']} with a market cap)"]
    if b["no_price"]:
        lines.append(f"{b['no_price']} had no market cap left at 24 h")
    if b.get("late"):
        lines.append(f"{b['late']} finished while the bot was off (last market cap it saw)")
    return "\n".join(lines)


def stats_card(st):
    fields = [("Last 7 days", _stats_lines(st["week"])), ("All time", _stats_lines(st["all"]))]
    fields += [(f"Band: {BAND_NAMES[k]}", _stats_lines(b)) for k, b in st["bands"].items() if b["posts"]]
    return {"title": "Candle bot: the whole record", "description": STATS_DESC, "color": 0xF7931A, "fields": fields,
            "footer": "Running-now posts are already moving -- not predictions; their Guess line is how past posts "
                      "like them went, not a promise. Not financial advice."}


def _sol(x):
    x = _num(x) or 0
    return f"{x:.1f}" if x < 10 else f"{x:,.0f}"


def bundle_line(b, status):
    """One short line about the buys in a coin's first 3 blocks (fits a phone)."""
    if status == "ok" and b:
        share = _num(b.get("supply_pct")) or 0
        if not b.get("wallets"):
            return "No buys in the first 3 blocks."
        return (f"{plural(b['wallets'], 'wallet')} bought {share:.0f}% of supply in the first 3 blocks "
                f"({_sol(b.get('sol'))} SOL, {_sol(b.get('sol_noncreator'))} SOL by non-creator wallets)")
    if status == "unknown":
        return "Couldn't check (the tracker didn't see this coin launch)."
    return "Couldn't check right now."


def _rating_title(c):
    rt = c.get("rating")
    return f" · {rt['emoji']} {rt['word']}" if rt else ""


def _safety_line(s):
    """"Safety: ✅ mint off · freeze off · LP burned" -- a ⚠ in front of anything that fails."""
    if not s:
        return "Safety: couldn't check"
    lp = _num(s.get("lp_locked_pct"))
    parts = [("mint off", s.get("mint_off") is True, "mint ON" if s.get("mint_off") is False else "mint n/a"),
             ("freeze off", s.get("freeze_off") is True,
              "freeze ON" if s.get("freeze_off") is False else "freeze n/a"),
             ("launch curve" if s.get("on_curve") else "LP burned", bool(s.get("on_curve") or (lp is not None and lp >= 95)),
              f"LP {lp:.0f}% locked" if lp is not None else "LP n/a")]
    good = all(ok for _, ok, _ in parts)
    return "Safety: " + ("✅ " if good else "") + " · ".join(txt if ok else f"⚠ {bad}" for txt, ok, bad in parts)


def short_card(mint, c):
    """The Running-now post (owner, 20 Oct: "theres quite alot and most people dont read it"): the rating in the title
    and 4-6 short lines. The address twice (owner, 23 Oct): the bare message text above the card for phones (hold,
    Copy Text) and the old box inside it for computers."""
    d, n, s, tr = c["d"], c["n"], c["safety"] or {}, c.get("tracker") or {}
    name = clean_name((d or {}).get("name") or tr.get("name"), fallback="Unknown coin")
    sym = clean_name((d or {}).get("symbol") or tr.get("symbol"), cap=10, fallback="") or None
    title = (f"{name} (${sym})" if sym else name) + _rating_title(c)
    lines = [f"{bold('MC ' + money(n['mc']))} · Liq {money(n['liq'])} · Age {age(c['age_min'])}"]
    if c.get("bundle_status") is not None:
        b = c.get("bundle")
        lines.append(f"Bundles: {_num(b.get('supply_pct')) or 0:.0f}% of supply in launch blocks "
                     f"({plural(b.get('wallets') or 0, 'wallet')})" if c["bundle_status"] == "ok" and b
                     else "Bundles: couldn't check")
    if c["safety"]:
        top10, creator = _num(s.get("top10")), _num(s.get("creator_pct"))
        lines.append(" · ".join([f"Holders {s['holders']:,}" if isinstance(s.get("holders"), int) else "Holders n/a",
                                 f"Top 10 hold {top10:.0f}%" if top10 is not None else "Top 10 n/a",
                                 f"Dev holds {creator:.0f}%" if creator is not None else "Dev n/a"]))
    chg, vol = _num(((d or {}).get("chg") or {}).get("h1")), ((d or {}).get("vol") or {}).get("h1")
    lines.append(f"1h {pct(chg)} · 1h vol {money(vol)}")
    if c.get("guess"):                                      # own line: tracking edits rewrite the first (MC) line
        lines.append(bold(c["guess"]["line"]))             # bold on the card only; kv guess:<id> keeps it plain
    lines.append(_safety_line(c["safety"]))
    flags = [x for x in c["flags"] if not x.startswith(("Mint authority is ON", "Freeze authority is ON"))]   # on Safety
    lines += [f"⚠️ {x}" for x in flags[:MAX_CARD_FLAGS]]
    rt = c.get("rating")
    return {"title": title[:256], "description": _cap("\n".join(lines), 4000), "color": rt["color"] if rt else None,
            "fields": [("Contract address", f"```\n{mint}\n```")],
            "footer": LABEL_POST if c.get("guess") else LABEL_NO_GUESS}


def coin_card(kind, mint, c):
    """kind "post" (Running now: the short card) or "scan" (#coin-scan reply, fuller); c: the facts gathered by
    cards.build. Nothing names another brand or carries a link."""
    if kind == "post" and c["d"]:
        return short_card(mint, c)
    d, n, s, sc, facts, tr = c["d"], c["n"], c["safety"], c["score"], c["facts"], c.get("tracker") or {}
    name = clean_name((d or {}).get("name") or tr.get("name"), fallback="Unknown coin")
    sym = clean_name((d or {}).get("symbol") or tr.get("symbol"), cap=10, fallback="") or None
    title = f"{name} (${sym})" if sym else name
    if d:
        title += _rating_title(c)
    fields = [("Contract address", f"```\n{mint}\n```")]           # a box: easy to select and copy
    if d:
        liq = f"Liq {money(n['liq'])}" + (f" ({n['liq_share']:.1f}% of MC)" if n["liq_share"] is not None else "")
        fields.append(("Market", f"MC {money(n['mc'])} | {liq}\nAge {age(c['age_min'])}"))
        lines = []
        for w in ("m5", "h1"):
            t = ((d.get("tx") or {}).get(w)) or {}
            b, sl = _num(t.get("buys")), _num(t.get("sells"))
            share = f" ({b / (b + sl) * 100:.0f}% buys)" if b is not None and sl is not None and b + sl else ""
            vol = money(((d.get("vol") or {}).get(w)))
            lines.append(f"{w[1:]}{w[0]}: {b or 0:,.0f} buys / {sl or 0:,.0f} sells{share} | {vol} vol"
                         if b is not None and sl is not None else f"{w[1:]}{w[0]}: n/a")
        chg = d.get("chg") or {}
        lines.append(f"MC change: 5m {pct(chg.get('m5'))} | 1h {pct(chg.get('h1'))} | 24h {pct(chg.get('h24'))}")
        fields.append(("Buying pressure", "\n".join(lines + [NOTE_TRADES])))
    if s:
        lp = _num(s.get("lp_locked_pct"))
        lock = ("On the launch curve (no pool to lock yet)" if s.get("on_curve")
                else f"Liquidity locked/burned: {lp:.0f}%" if lp is not None else "Liquidity lock: n/a")
        top1, top10 = _num(s.get("top1")), _num(s.get("top10"))
        holders = f"{s['holders']:,}" if isinstance(s.get("holders"), int) else "n/a"
        creator = _num(s.get("creator_pct"))
        fields.append(("Safety check", "\n".join([
            f"Mint authority {_switch(s.get('mint_off'))} | Freeze authority {_switch(s.get('freeze_off'))}", lock,
            f"Top-1 / top-10 wallets: {top1:.1f}% / {top10:.1f}% (pools left out)" if top1 is not None and top10
            is not None else "Top wallets: n/a",
            f"Holders: {holders} | Linked-wallet flags: {s.get('linked') if s.get('linked') is not None else 'n/a'} | "
            f"Creator holds: {f'{creator:.1f}%' if creator is not None else 'n/a'}", NOTE_WALLETS])))
    elif d:
        fields.append(("Safety check", "No safety report for this coin yet."
                       if c["safety_status"] == "missing" else "Safety data unavailable right now."))
    if d and c.get("bundle_status") is not None:
        fields.append(("Launch bundles", bundle_line(c.get("bundle"), c["bundle_status"])))
    if d:
        fields.append(("Risk flags", _bullets(c["flags"], NO_FLAGS)))
    if facts is None:
        fields.append(("Candle tracker", "Tracker data unavailable right now."))
    elif not facts.get("seen"):
        fields.append(("Candle tracker", "Not seen launching by the tracker."))
    else:
        born, grad = _num(facts.get("created")), _num(facts.get("graduated_at"))
        parts = [f"Saw it launch {age((c['now'] - born) / 60)} ago" if born else "Saw it launch"]
        if grad and born:
            parts.append(f"graduated {age((grad - born) / 60)} after launch")
        if isinstance(facts.get("creator_launches_24h"), int):
            parts.append(f"creator launched {plural(facts['creator_launches_24h'], 'coin')} in 24 h")
        same = facts.get("same_name_1h")
        parts.append(f"{plural(same, 'other coin')} used this name in the last hour" if same
                     else "no copycat names this hour")
        if tr.get("peak_m5"):
            parts.append(f"peak {int(_num(tr['peak_m5']) or 0)} trades / 5 min")
        fields.append(("Candle tracker", " | ".join(parts)))
    if d:
        if c["impact"] is not None:
            fields.append(("Buy size", "A $100 buy moves the market cap about "
                           + ("under 0.1%" if c["impact"] < 0.1 else f"{c['impact']:.1f}%")))
    if kind == "post" and d:
        fields.append(("Result tracking", f"Reference MC {money(n['mc'])}. Replies "
                       "below report 2x/3x/5x/10x, a -50% drop and the 24 h result. /stats shows the whole record, "
                       "losses included."))
    if kind == "scan" and d:
        soc = d.get("soc")
        fields.append(("Socials", f"{len(soc) if isinstance(soc, list) else 'n/a'} listed | website "
                       f"{_yes((_num(d.get('web')) or 0) > 0)} (links not shown)"))
    if c.get("notes"):
        fields.append(("Notes", _cap("\n".join(c["notes"]))))
    rt = c.get("rating")
    return {"title": title[:256], "description": DESC_RATING if d else "", "color": rt["color"] if rt else None,
            "fields": fields, "footer": LABEL_RUNNING if kind == "post" else LABEL_SCAN}
