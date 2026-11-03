"""Self-tune, with limits (owner picked it 23 Oct 19:14 UTC). Once a day, at a quiet time, a one-shot run
(`python -m discord_bot.tuner`, from the user crontab -- never inside the bot's event loop) may move ONE of three settings,
by at most two grid steps, and only when the last 7 days of matured calls say it helps on BOTH halves of that week:

  good   RATING_GOOD_VOL_MC   0.40 - 1.00 (step 0.10)    1 h volume / MC at or under this: Good
  weak   RATING_WEAK_VOL_MC   1.20 - 2.50 (step 0.10)    at or over this: Weak; always >= good + 0.30
  min_mc CALL_MIN_MC          $20K - $40K (step $2.5K)   no post under this market cap

Window: calls 24 h - 8 days old (their 24 h is over) that have price data. The older 5 days are the fit, the newest 2 the
check. A change is made only if the setting's best value on the fit also passes on the check:
  min_mc  dump-first (-50% before +50%) falls >= 5 points, 2x runners fall <= 10%, posts never cut by more than a third.
          Coins that passed every filter but were under the floor at the time ("shadow" calls, from the tracker's
          snapshots) count too, so a lower floor can be judged.
  bands   the Weak - Good dump-first gap widens, with >= 25 coins in each band.
Two matured days after a change it is checked against the old value on those days; worse = put back, and no change for
7 days. Idle (with a note) when < 80% of the window's posts have price data, the tracker logged pump.fun errors in the
last 24 h, or there are < 100 fit / < 40 check posts. Off: data/discord/TUNER_OFF exists, or TUNER_ENABLED = False.

The bot reads data/discord/tuned.json each round through load(); anything missing, unreadable or out of bounds falls back
to the defaults (clamped). Every decision goes to tuned_history.jsonl; a one-line note goes to the owner's private
channel through the server health check's own sender (this module never reads the webhook). Read-only on the tracker's
and the bot's data (sqlite mode=ro, day files); writes only tuned.json, tuned_history.jsonl and its note file."""
import ast
import gzip
import json
import math
import os
import re
import sqlite3
import subprocess
import sys
import time
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "discord"
TUNED, HISTORY, NOTE, OFF = (DATA / "tuned.json", DATA / "tuned_history.jsonl", DATA / "tuner_note.txt",
                             DATA / "TUNER_OFF")
TRACKER_DATA = Path(os.environ.get("TRACKER_DATA") or ROOT / "data" / "v1")
HEALTH = Path.home() / "candle" / "health" / "health_check.py"          # its --post sends a file to the owner's channel
TUNER_ENABLED = True

DEFAULTS = {"good": 0.70, "weak": 1.60, "min_mc": 20_000.0}            # score.RATING_*_VOL_MC, core.CALL_MIN_MC
BOUNDS = {"good": (0.40, 1.00), "weak": (1.20, 2.50), "min_mc": (20_000.0, 40_000.0)}
STEP = {"good": 0.10, "weak": 0.10, "min_mc": 2_500.0}
MAX_STEPS = 2
BAND_GAP = 0.30                                                          # weak >= good + 0.30
DAY = 86400
WINDOW_DAYS, CHECK_DAYS = 7, 2                                           # fit = the older 5 days
MATURE_S, COVER_H = DAY, 23                                              # a call's 24 h is over; candles reach 23 h
MIN_PRICED, MIN_FIT, MIN_CHECK, MIN_BAND = 0.80, 100, 40, 25
DUMP_DROP, RUNNERS_KEEP, POSTS_KEEP = 0.05, 0.90, 2 / 3
BAND_MIN_WIDEN = 0.03          # the Weak - Good gap must widen by 3 points on BOTH halves (24 Oct: on the replay a
                               # 1-point widening -- noise -- would have moved Weak 1.60 -> 1.80)
UNDO_DAYS, HOLD_DAYS = 2, 7
PUMP_NET_ERRORS = 10                       # network errors to pump.fun in 24 h that count as trouble (a few are normal)
# 1 Nov (research/callouts/tuner_idle): the tracker always gets some 404 / 503 answers (~8% of candle calls), so "any
# odd answer" kept the tuner idle for good. From the tracker's own status counters: trouble when more than this share of
# its pump.fun candle calls in the last 24 h failed with an answer other than 200 / 429.
PUMP_FAIL_SHARE = 0.10
PUMP_MIN_CALLS = 50                        # fewer counted calls than this: fall back to "any odd answer" (as before)
POST_SNAP_S = 3 * 3600                     # a post's vol/MC: the tracker snapshot at most 3 h before it
# the bot's Running-now filters, for the shadow calls (tracker.api RUN_MIN_*, core.CALL_MIN_CHG_M5, score.UNBACKED_VOL_MC)
RUN_MIN_RISE_PCT, RUN_MIN_VOL_H1, CALL_MIN_CHG_M5, UNBACKED_VOL_MC = 20, 2_000, -10, 0.20
RUN_BUSY_M5, RUN_BUSY_H1 = 30, 50       # tracker.api running_candidates: last_m5 / peak_m5 >= 30 or last_h1 >= 50 txns


# ------------------------------------------------------------------ settings the bot reads
def clamp(values):
    """Any dict -> a valid setting set: unknown / broken values -> the default, each clamped to its bounds, and a band
    pair closer than BAND_GAP -> both defaults."""
    out = {}
    for k, d in DEFAULTS.items():
        try:
            v = float((values or {}).get(k, d))
        except (TypeError, ValueError, AttributeError):
            v = d
        lo, hi = BOUNDS[k]
        out[k] = d if not math.isfinite(v) else min(max(v, lo), hi)
    if out["weak"] < out["good"] + BAND_GAP - 1e-9:
        out["good"], out["weak"] = DEFAULTS["good"], DEFAULTS["weak"]
    return out


def load(path=TUNED):
    """What the bot uses this round. Never raises: no file / bad file -> the defaults."""
    try:
        return clamp(json.loads(Path(path).read_text(encoding="utf-8")).get("values"))
    except Exception:
        return dict(DEFAULTS)


def grid(key, cur):
    """The values one run may switch `key` to: on the grid, within MAX_STEPS steps of `cur`, inside the bounds."""
    lo, hi = BOUNDS[key]
    out = []
    for i in range(-MAX_STEPS, MAX_STEPS + 1):
        v = round(cur + i * STEP[key], 6)
        if i and lo - 1e-9 <= v <= hi + 1e-9:
            out.append(v)
    return out


# ------------------------------------------------------------------ the decision (pure)
def band_of(vm, good, weak):
    return None if vm is None else "good" if vm <= good else "weak" if vm >= weak else "ok"


def rate(xs, key):
    return sum(x[key] for x in xs) / len(xs) if xs else None


def mc_view(calls, floor):
    """Calls a floor would have posted (posts + shadows at or over it) -> (n, dump-first share, 2x runners)."""
    sel = [c for c in calls if c["mc"] is not None and c["mc"] >= floor - 1e-6]
    return len(sel), rate(sel, "dump"), sum(c["x2"] for c in sel)


def band_view(posts, good, weak):
    """-> (Weak - Good dump-first gap, {band: n}) on posts with a vol/MC."""
    by = {"good": [], "ok": [], "weak": []}
    for c in posts:
        b = band_of(c["vm"], good, weak)
        if b:
            by[b].append(c)
    n = {b: len(v) for b, v in by.items()}
    gap = rate(by["weak"], "dump") - rate(by["good"], "dump") if by["weak"] and by["good"] else None
    return gap, n


def mc_passes(calls, cur, cand):
    n0, d0, r0 = mc_view(calls, cur)
    n1, d1, r1 = mc_view(calls, cand)
    return (n0 > 0 and n1 > 0 and d1 <= d0 - DUMP_DROP + 1e-9 and r1 >= RUNNERS_KEEP * r0 - 1e-9
            and n1 >= POSTS_KEEP * n0 - 1e-9), (d0 - d1 if n0 and n1 else None)


def bands_pass(posts, cur, cand):
    g0, _ = band_view(posts, cur["good"], cur["weak"])
    g1, n1 = band_view(posts, cand["good"], cand["weak"])
    ok = g0 is not None and g1 is not None and g1 > g0 + BAND_MIN_WIDEN + 1e-9 and min(n1.values()) >= MIN_BAND
    return ok, (g1 - g0 if g0 is not None and g1 is not None else None)


def propose(fit, cur):
    """Each setting's best change on the fit half -> [(key, value, gain)], biggest gain first (points of dump-first for
    the floor, of the Weak - Good gap for the bands). Only these -- one per setting -- go to the check."""
    posts = [c for c in fit if c["kind"] == "post"]
    out = []
    for key in ("min_mc", "good", "weak"):
        best = None
        for v in grid(key, cur[key]):
            cand = dict(cur, **{key: v})
            if key != "min_mc" and cand["weak"] < cand["good"] + BAND_GAP - 1e-9:
                continue
            ok, gain = mc_passes(fit, cur[key], v) if key == "min_mc" else bands_pass(posts, cur, cand)
            if ok and (best is None or gain > best[2] + 1e-9):
                best = (key, v, gain)
        if best:
            out.append(best)
    return sorted(out, key=lambda p: -p[2])


def confirm(check, cur, key, value):
    if key == "min_mc":
        return mc_passes(check, cur["min_mc"], value)[0]
    return bands_pass([c for c in check if c["kind"] == "post"], cur, dict(cur, **{key: value}))[0]


def worse(calls, key, old, new, cur):
    """After a change: did `new` do worse than `old` would have on the same calls? (None: can't tell -- too few.)"""
    if key == "min_mc":
        n0, d0, _ = mc_view(calls, old)
        n1, d1, _ = mc_view(calls, new)
        return None if min(n0, n1) < MIN_CHECK else d1 > d0 + 1e-9      # review 24 Oct: never on a handful
    posts = [c for c in calls if c["kind"] == "post"]
    g_old, n_old = band_view(posts, **{**{k: cur[k] for k in ("good", "weak")}, key: old})
    g_new, n_new = band_view(posts, **{**{k: cur[k] for k in ("good", "weak")}, key: new})
    if g_old is None or g_new is None or min(n_old.values()) < MIN_BAND or min(n_new.values()) < MIN_BAND:
        return None
    return g_new < g_old - 1e-9


def decide(calls, posts_in_window, history, now, pump_trouble, values=None):
    """The whole daily decision, pure. calls: priced calls in the window ({kind, t, mc, vm, dump, x2}); posts_in_window:
    how many posts the window has with or without price data; history: earlier decision records (oldest first);
    pump_trouble: None or the reason the tracker's pump.fun data is suspect. -> (values to use from now, record)."""
    cur = clamp(values if values is not None else current_from(history))
    rec = {"t": now, "values": cur, "action": "idle", "why": ""}
    split = now - MATURE_S - CHECK_DAYS * DAY
    fit = [c for c in calls if c["t"] < split]
    check = [c for c in calls if c["t"] >= split]
    priced_posts = sum(1 for c in calls if c["kind"] == "post")
    rec["counts"] = {"posts": posts_in_window, "priced_posts": priced_posts,
                     "fit_posts": sum(1 for c in fit if c["kind"] == "post"),
                     "check_posts": sum(1 for c in check if c["kind"] == "post"),
                     "shadows": sum(1 for c in calls if c["kind"] == "shadow")}

    # data the tuner can't trust: no change, and no judging of an earlier change either (review 24 Oct)
    distrust = None
    if pump_trouble:
        distrust = f"tracker pump.fun trouble in the last 24 h ({pump_trouble})"
    elif not posts_in_window or priced_posts < MIN_PRICED * posts_in_window:
        distrust = f"only {priced_posts} of {posts_in_window} window posts have price data (< 80%)"

    # 1. a change two matured days old is judged first
    pend = pending(history)
    if pend:
        due = pend["t"] + UNDO_DAYS * DAY + MATURE_S
        if now >= due and distrust and now < due + 3 * DAY:
            rec.update(action="wait", why=f"{pend['key']} change not judged today: {distrust}")
            return cur, rec
        if now >= due:
            span = [c for c in calls if pend["t"] <= c["t"] < pend["t"] + UNDO_DAYS * DAY]
            w = worse(span, pend["key"], pend["old"], pend["new"], cur)
            if w is None and now < due + 3 * DAY:
                rec.update(action="wait", why=f"too few priced calls yet to judge the {pend['key']} change")
                return cur, rec
            if w:
                cur = clamp(dict(cur, **{pend["key"]: pend["old"]}))
                rec.update(action="undo", key=pend["key"], old=pend["new"], new=pend["old"], values=cur,
                           hold_until=now + HOLD_DAYS * DAY,
                           why=f"{pend['key']} {fmt(pend['key'], pend['new'])} did worse than "
                               f"{fmt(pend['key'], pend['old'])} on its first 2 days: put back, no change for 7 days")
                return cur, rec
            rec.update(action="kept" if w is False else "kept_unjudged", key=pend["key"],
                       why=f"{pend['key']} {fmt(pend['key'], pend['new'])} did no worse than "
                           f"{fmt(pend['key'], pend['old'])} on its first 2 days" if w is False else
                           f"{pend['key']} change couldn't be judged in 5 days: kept")
            return cur, rec
        rec.update(action="wait", why=f"{pend['key']} change from {day_of(pend['t'])} is judged on {day_of(due)}")
        return cur, rec

    # 2. hold after an undo
    hold = max((h.get("hold_until") or 0 for h in history), default=0)
    if now < hold:
        rec["why"] = f"holding after an undo until {day_of(hold)}"
        return cur, rec

    # 3. idle when the data can't be trusted or is too thin
    if distrust:
        rec["why"] = distrust
        return cur, rec
    if rec["counts"]["fit_posts"] < MIN_FIT or rec["counts"]["check_posts"] < MIN_CHECK:
        rec["why"] = f"too few posts: fit {rec['counts']['fit_posts']} (need {MIN_FIT}), check " \
                     f"{rec['counts']['check_posts']} (need {MIN_CHECK})"
        return cur, rec

    # 4. each setting's best change on the fit half; the biggest one the check half confirms (one setting a day)
    props = propose(fit, cur)
    if not props:
        rec.update(action="same", why="no setting does better on the older 5 days")
        return cur, rec
    ok = [p for p in props if confirm(check, cur, p[0], p[1])]
    if not ok:
        rec.update(action="same", tried={k: v for k, v, _ in props},
                   why=", ".join(f"{k} {fmt(k, v)}" for k, v, _ in props) + " looked better on the older 5 days but "
                                                                           "not on the newest 2")
        return cur, rec
    key, v, gain = ok[0]
    new = clamp(dict(cur, **{key: v}))
    rec.update(action="switch", key=key, old=cur[key], new=new[key], values=new, gain=round(gain, 4),
               why=f"{key} {fmt(key, cur[key])} -> {fmt(key, new[key])}: better on both halves of the week")
    return new, rec


def current_from(history):
    for h in reversed(history):
        if h.get("values"):
            return h["values"]
    return dict(DEFAULTS)


def pending(history):
    """The last switch, if no kept / undo record has judged it yet."""
    for h in reversed(history):
        if h.get("action") in ("kept", "kept_unjudged", "undo"):
            return None
        if h.get("action") == "switch":
            return {"t": h["t"], "key": h["key"], "old": h["old"], "new": h["new"]}
    return None


def floor_at(history, t):
    """The CALL_MIN_MC in force at time t (the default before the first record)."""
    f = DEFAULTS["min_mc"]
    for h in history:
        if h["t"] <= t and h.get("values"):
            f = clamp(h["values"])["min_mc"]
    return f


def fmt(key, v):
    return f"${v / 1000:g}K" if key == "min_mc" else f"{v:.2f}"


def day_of(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%d %b %H:%M UTC")


def note(rec):
    v = rec["values"]
    c = rec.get("counts") or {}
    return (f"Callout self-tune {datetime.fromtimestamp(rec['t'], timezone.utc):%d %b}: {rec['action']} -- {rec['why']}. "
            f"Now: Good <= {v['good']:.2f}, Weak >= {v['weak']:.2f}, min MC {fmt('min_mc', v['min_mc'])}"
            + (f" ({c.get('priced_posts', 0)}/{c.get('posts', 0)} window posts priced)" if c else ""))


# ------------------------------------------------------------------ price outcome of one call (as outcomes.py)
def known_up_to(rec):
    """Until when a candle record's prices are known: its fetch time, or where its list ends when it says so ("until":
    since the 29 Oct switch to pump.fun's website API a late fetch stops at the tracker's cut, 15 h / 25.5 h)."""
    until = rec.get("until")
    return min(rec["fetched"], until) if isinstance(until, (int, float)) else rec["fetched"]


def outcome(c1, c5, t):
    """-> {"dump": 0/1, "x2": 0/1} when the call's 24 h is covered by candles, else None."""
    one, five = (c1 or (0, []))[1], (c5 or (0, []))[1]
    base, iv = (one, 60) if one else (five, 300)
    full = [c for c in base if c[0] + iv <= t]
    if not full or base[-1][0] + iv < t:
        return None
    at, start = full[-1][4], full[-1][0] + iv
    end1 = (one[-1][0] + 60) if one else start
    later = sorted([c for c in one if c[0] >= start] + [c for c in five if c[0] >= max(start, end1)])
    later = [c for c in later if c[0] < t + DAY]
    known = max((c1 or (0, []))[0], (c5 or (0, []))[0])
    if not later or not at or at <= 0 or (min(known, t + DAY) - t) / 3600 < COVER_H:
        return None
    first = "neither"
    for c in later:
        up, dn = c[2] >= 1.5 * at, c[3] <= 0.5 * at
        if up or dn:
            first = "both" if up and dn else "up" if up else "down"
            break
    return {"dump": int(first == "down"), "x2": int(max(c[2] for c in later) >= 2 * at)}


# ------------------------------------------------------------------ reading the data (read-only)
def _num(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _ro(path):
    return sqlite3.connect("file:" + quote(Path(path).as_posix(), safe="/:") + "?mode=ro", uri=True, timeout=5)


def _mint(line):
    i = line.find('"mint":')
    if i < 0:
        return None
    j = line.find('"', i + 7)
    return line[j + 1:line.find('"', j + 1)]


def _days(dirs, kind, lo, hi):
    """Day files of `kind` whose UTC date can hold times lo..hi (one spare day each side), every data folder."""
    want = {(datetime.fromtimestamp(lo, timezone.utc) + timedelta(days=i)).strftime("%Y-%m-%d")
            for i in range(-1, int((hi - lo) // DAY) + 3)}
    return [p for d in dirs for p in sorted((Path(d) / kind).glob("*.jsonl.gz")) if p.name[:10] in want]


def _lines(p):
    try:
        with gzip.open(p, "rt", encoding="utf-8") as f:
            for line in f:
                yield line
    except (EOFError, OSError, zlib.error, UnicodeDecodeError):
        return              # today's file is still being written, or a member cut off by a killed flush: what's there


def _json(line):
    """One day-file line as a dict, or None (a damaged line never stops the run -- review 24 Oct)."""
    try:
        o = json.loads(line)
    except ValueError:
        return None
    return o if isinstance(o, dict) else None


def best_pair(pairs):
    pairs = [x for x in pairs or [] if isinstance(x, dict)]
    if not pairs:
        return None
    return max(pairs, key=lambda x: (x.get("dex") != "pumpfun", _num((x.get("vol") or {}).get("h1")) or 0))


def running_ok(p):
    """Would the bot's Running-now round have taken this pair (apart from the market-cap floor)?"""
    chg, vol = p.get("chg") or {}, _num((p.get("vol") or {}).get("h1"))
    mc = _num(p.get("mc")) or _num(p.get("fdv"))
    h1, m5 = _num(chg.get("h1")), _num(chg.get("m5"))
    if h1 is None or h1 < RUN_MIN_RISE_PCT or not vol or vol < RUN_MIN_VOL_H1 or not mc:
        return False
    if m5 is not None and m5 <= CALL_MIN_CHG_M5:
        return False
    tx = p.get("tx") or {}
    busy = lambda w: sum(_num((tx.get(w) or {}).get(k)) or 0 for k in ("buys", "sells"))
    if busy("m5") < RUN_BUSY_M5 and busy("h1") < RUN_BUSY_H1:
        return False                    # the tracker's Running-now candidates must be busy (review 24 Oct)
    return not (p.get("dex") == "pumpfun" and vol < UNBACKED_VOL_MC * mc)


def posts_from(state_db, channel, lo, hi, now):
    """-> ([(t, mint, ref_mc, vol/MC the bot rated it on or None)] of the posts in `channel` made lo..hi, the mints
    the bot had posted or skipped by `now`). No channel: no posts (never guess -- the dry run's channel is busy too)."""
    db = _ro(state_db)
    try:
        rows = db.execute("SELECT posted, mint, ref_mc, channel, message_id FROM tracked WHERE posted >= ? AND "
                          "posted < ?", (lo, hi)).fetchall()
        known = {m for (m,) in db.execute("SELECT mint FROM tracked WHERE posted <= ?", (now,))}
        known |= {m for (m,) in db.execute("SELECT mint FROM posted WHERE ts <= ?", (now,))} if _has(db, "posted") \
            else set()
        kv = dict(db.execute("SELECT key, value FROM kv WHERE key LIKE 'bundle_skip:%' OR key LIKE 'volmc:%'"))
    finally:
        db.close()
    known |= {k.split(":", 1)[1] for k, v in kv.items() if k.startswith("bundle_skip:") and (_num(v) or 0) <= now}
    if channel is None:
        return [], known
    return [(r[0], r[1], _num(r[2]), _num(kv.get(f"volmc:{r[4]}"))) for r in rows if r[3] == channel], known


def _has(db, table):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def live_channel(state_db):
    """The live post channel's id, as the bot remembered it (state.db kv "channel:<basic>"), or None."""
    try:
        from discord_bot.config import load_config
        name = load_config().channels["basic"]
        db = _ro(state_db)
        try:
            row = db.execute("SELECT value FROM kv WHERE key=?", (f"channel:{name}",)).fetchone()
        finally:
            db.close()
        return row[0] if row else None
    except Exception:
        return None


def gather(now, dirs, state_db, history, channel=None, instant=None):
    """Every call in the window as the bot / tracker knew it at `now` -> (priced calls, posts in window, stats).
    dirs: tracker data folders (snapshots/, candles/); nothing dated after `now` is used. instant: set of copycat
    "instant" mints to leave out of the shadows (the tracker's Running-now list does), or None."""
    lo, hi = now - MATURE_S - WINDOW_DAYS * DAY, now - MATURE_S
    posts, known = posts_from(state_db, channel, lo, hi, now)
    want_post = {}
    for t, m, mc, vm in posts:
        if vm is None:                                # older posts: the tracker snapshot before the post stands in
            want_post.setdefault(m, []).append(t)
    snap_post = {}                                    # (mint, t) -> (ts, vol/MC) latest snapshot at or before the post
    shadow = {}                                       # mint -> (ts, mc, vol/MC) first qualifying under the floor
    for p in _days(dirs, "snapshots", lo - POST_SNAP_S, now):
        for line in _lines(p):
            if '"pairs": []' in line or '"pairs":[]' in line:
                continue
            m = _mint(line[:120])
            if m is None:
                continue
            o = None
            if m in want_post:
                o = _json(line)
                if o is None or not isinstance(o.get("ts"), (int, float)) or o["ts"] > now:
                    continue
                pr = best_pair(o.get("pairs"))
                mc = pr and (_num(pr.get("mc")) or _num(pr.get("fdv")))
                vol = pr and _num((pr.get("vol") or {}).get("h1"))
                for t in want_post[m]:
                    if t - POST_SNAP_S <= o["ts"] <= t and mc and vol is not None:
                        if (m, t) not in snap_post or o["ts"] > snap_post[(m, t)][0]:
                            snap_post[(m, t)] = (o["ts"], vol / mc)
            if m in known or (instant and m in instant):
                continue
            o = o or _json(line)
            if o is None or not isinstance(o.get("ts"), (int, float)):
                continue
            if not (lo <= o["ts"] < hi) or o["ts"] > now or (_num(o.get("age")) or 0) >= 1440:
                continue
            pr = best_pair(o.get("pairs"))
            if pr is None or not running_ok(pr):
                continue
            mc = _num(pr.get("mc")) or _num(pr.get("fdv"))
            if mc < BOUNDS["min_mc"][0] or mc >= floor_at(history, o["ts"]):
                continue
            if m not in shadow or o["ts"] < shadow[m][0]:
                shadow[m] = (o["ts"], mc, _num((pr.get("vol") or {}).get("h1")) / mc)
    targets = {m for _, m, _, _ in posts} | set(shadow)
    c1, c5 = {}, {}
    for p in _days(dirs, "candles", lo, now):
        for line in _lines(p):
            m = _mint(line[:120])
            if m not in targets:
                continue
            o = _json(line)
            if o is None or not isinstance(o.get("fetched"), (int, float)) or not isinstance(o.get("candles"), list) \
                    or o["fetched"] > now:
                continue
            slot = c1 if o.get("interval") == "1m" else c5 if o.get("interval") == "5m" else None
            if slot is not None and (m not in slot or o["fetched"] >= slot[m][2]):
                slot[m] = (known_up_to(o), [tuple(x) for x in o["candles"] if isinstance(x, list) and len(x) == 5],
                           o["fetched"])
    calls = []
    for t, m, mc, vm in posts:
        o = outcome(c1.get(m), c5.get(m), t)
        if o:
            if vm is None:
                vm = (snap_post.get((m, t)) or (None, None))[1]
            calls.append({"kind": "post", "t": t, "mint": m, "mc": mc, "vm": vm, **o})
    for m, (ts, mc, vm) in shadow.items():
        o = outcome(c1.get(m), c5.get(m), ts)
        if o:
            calls.append({"kind": "shadow", "t": ts, "mint": m, "mc": mc, "vm": vm, **o})
    stats = {"posts": len(posts), "shadows": len(shadow), "posts_with_vm": sum(1 for c in calls if c["kind"] == "post"
                                                                            and c["vm"] is not None),
             "posts_with_bot_vm": sum(1 for p in posts if p[3] is not None)}
    return calls, len(posts), stats


def instant_mints(tracker_db, lo):
    try:
        db = _ro(tracker_db)
        try:
            return {m for (m,) in db.execute("SELECT mint FROM coins WHERE created >= ? AND COALESCE(instant, 0) = 1",
                                             (lo,))}
        finally:
            db.close()
    except sqlite3.Error:
        return None


LOG_TIME = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (.*)$")


STATUS_LANE = re.compile(r"'candles': (\{[^{}]*\})")          # the tracker's candle lane (since 30 Oct)
STATUS_PUMP = re.compile(r" pump=(\{[^{}]*\})")                # all pump.fun calls (before the lanes)


def _candle_counts(line):
    m = STATUS_LANE.search(line) or STATUS_PUMP.search(line)
    if not m:
        return None
    try:
        c = ast.literal_eval(m.group(1))
    except (ValueError, SyntaxError):
        return None
    return c if isinstance(c, dict) and isinstance(c.get("calls"), int) else None


def _failed(c):
    """{code: count} of the answers other than 200 / 429 (keys like 's404')."""
    return {k[1:]: v for k, v in c.items() if re.fullmatch(r"s\d{3}", k) and k != "s429" and isinstance(v, int)}


def pump_trouble(log_text, now, to_epoch=lambda s: time.mktime(time.strptime(s, "%Y-%m-%d %H:%M:%S"))):
    """None, or why the tracker's pump.fun data of the last 24 h is suspect: more than PUMP_FAIL_SHARE of its candle
    calls failed (other than 429), from the status lines' counters (cumulative per run; a drop = a restart); with too
    few counted calls, any answer other than 200 / 429 from a pump.fun host, as before; or >= PUMP_NET_ERRORS network
    errors. The tracker logs in the server's local time (to_epoch)."""
    bad, net = [], 0
    calls, fails, prev = 0, {}, None
    for line in log_text.splitlines():
        m = LOG_TIME.match(line)
        if not m:
            continue
        try:
            t = to_epoch(m.group(1))
        except ValueError:
            continue
        if not (now - DAY <= t <= now):
            continue
        if m.group(2).startswith("status "):
            c = _candle_counts(m.group(2))
            if c is not None:
                if prev is not None:                  # the first status line in the window is the baseline
                    restart = c["calls"] < prev["calls"]
                    calls += c["calls"] - (0 if restart else prev["calls"])
                    for k, v in _failed(c).items():
                        fails[k] = fails.get(k, 0) + v - (0 if restart else _failed(prev).get(k, 0))
                prev = c
            continue
        s = re.match(r"http (\d{3}) (\S*pump\.fun)", m.group(2))
        if s and s.group(1) != "429":
            bad.append(s.group(1))
        elif re.match(r"http error \S*pump\.fun", m.group(2)):
            net += 1
    if calls >= PUMP_MIN_CALLS:
        n = sum(fails.values())
        if n > PUMP_FAIL_SHARE * calls:
            return f"{n} of {calls} candle calls failed (http {', '.join(sorted(k for k, v in fails.items() if v))})"
    elif bad:
        return f"http {', '.join(sorted(set(bad)))} answers"
    if net >= PUMP_NET_ERRORS:
        return f"{net} network errors"
    return None


# ------------------------------------------------------------------ the daily run
def read_history(path=HISTORY):
    out = []
    try:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            try:
                h = json.loads(line)
            except ValueError:
                continue
            if isinstance(h, dict) and isinstance(h.get("t"), (int, float)):   # review 24 Oct: skip junk lines
                out.append(h)
    except OSError:
        pass
    return out


def log_tail(path, size=4_000_000):
    """The last `size` bytes of the tracker's log (never the whole file in memory)."""
    with open(path, "rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - size))
        return f.read().decode("utf-8", errors="replace")


def write_atomic(path, text):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def run(now=None, dry=False, send=True):
    """One daily run -> its record. dry: decide and print, write nothing, send nothing."""
    now = now or time.time()
    history = read_history()
    if not TUNER_ENABLED or OFF.exists():
        rec = {"t": now, "values": load(), "action": "off", "why": "turned off (TUNER_OFF file or TUNER_ENABLED)"}
    else:
        try:
            try:
                trouble = pump_trouble(log_tail(TRACKER_DATA / "tracker.out"), now)
            except OSError:
                trouble = "tracker.out unreadable"
            state_db = DATA / "state.db"
            channel = live_channel(state_db)
            if channel is None:
                trouble = trouble or "the live post channel's id isn't known (state.db / config.json)"
            calls, n_posts, stats = gather(now, [TRACKER_DATA], state_db, history, channel=channel,
                                           instant=instant_mints(TRACKER_DATA / "tracker.db", now - 9 * DAY))
            values, rec = decide(calls, n_posts, history, now, trouble, values=load())
            rec["data"] = stats
        except Exception as e:                        # say so (history + note) instead of dying silently every day
            rec = {"t": now, "values": load(), "action": "error",
                   "why": f"the daily run failed ({type(e).__name__}: {str(e)[:120]}) -- nothing changed"}
    if dry:
        print(json.dumps(rec, indent=1))
        print(note(rec))
        return rec
    DATA.mkdir(parents=True, exist_ok=True)
    with open(HISTORY, "a", encoding="utf-8") as f:            # the record first: a change the history doesn't know
        f.write(json.dumps(rec) + "\n")                        # about could never be judged (review 24 Oct)
    if rec["action"] in ("switch", "undo"):
        write_atomic(TUNED, json.dumps({"values": rec["values"], "t": now, "why": rec["why"]}, indent=1))
    write_atomic(NOTE, note(rec))
    if send and HEALTH.exists():
        subprocess.run([sys.executable, "-I", str(HEALTH), "--post", str(NOTE)], timeout=60, check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return rec


if __name__ == "__main__":
    run(dry="--dry" in sys.argv, send="--no-send" not in sys.argv)
