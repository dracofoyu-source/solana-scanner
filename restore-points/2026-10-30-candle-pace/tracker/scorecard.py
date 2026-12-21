"""Stage 3: the honest scorecard of the live alerts -- the same bar the lab used, on alerts graded 24 h after they were
written. Light on purpose (json, sqlite, math): the tracker's API serves it without loading pandas or scikit-learn.

Per idea -- one lab freeze's try (the same try id in another freeze is another idea, never mixed): alerts written,
graded, runners, hit rate against the idea's base rate in the lab's learn period, the $50 paper test at the alert's real
time, a lottery mark and an exact "could it be luck" test. Status:
- "Nothing has passed the bar yet": no idea is live (live.json missing or empty).
- "Unproven": fewer than PROVEN_MIN graded alerts, or below the bar on any part.
- "Proven": at least PROVEN_MIN graded, and the bar passes (>= 1 runner in 20, paper test not losing, >= 3 different
  winning coins, not luck, not a lottery) on all of them, on the latest PROVEN_MIN, and on the older and the newer half
  separately (two separate periods, as the lab needed). Alerts given up on ("no price data") are in every part, counted
  as $50 lost. The luck limit is shared by the live ideas (0.05 / their number): "any one of N" passing by luck stays
  rare. (Practice picks: shared by every practice try so far, and never "Proven" -- see tracker/practice.py card().)
Nothing here trades.
"""
import json
import math
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from tracker.money import paper_trade

PROVEN_MIN = 200          # graded alerts before an idea can be called proven (stage-3 plan, step 5)
BAR_HIT, BAR_RUNNERS, LUCK_P, LOTTERY_SHARE = 1 / 20, 3, 0.05, 0.5    # lab.py's bar, copied (lab.py loads pandas)
CARD_COLS = ("id", "mint", "try_id", "freeze_id", "moment_min", "created", "alert_ts", "sol_usd", "graded_ts", "runner",
             "entry_sol", "p24_x", "mins_to_10x", "grade_note")        # not the clue rows: they make the book big


def _ro(path):
    db = sqlite3.connect("file:" + quote(Path(path).as_posix(), safe="/:") + "?mode=ro", uri=True, timeout=2)
    db.row_factory = sqlite3.Row
    return db


def luck_p(n, k, p):
    """P(at least k runners in n alerts) if each ran with the base rate p (exact binomial tail)."""
    if n <= 0 or p is None:
        return None
    p = min(max(float(p), 0.0), 1.0)
    if k <= 0:
        return 1.0
    if p <= 0.0:
        return 0.0
    if p >= 1.0:
        return 1.0
    total = 0.0
    for i in range(k, n + 1):
        total += math.exp(math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1)
                          + i * math.log(p) + (n - i) * math.log1p(-p))
    return min(total, 1.0)


def lottery(contribs):
    total = sum(contribs)
    if total <= 0:
        return False
    return sum(sorted(contribs, reverse=True)[:2]) > LOTTERY_SHARE * total


def paper_of(alert, migrated_s=None, fallback_sol_usd=None):
    """The lab's $50 paper test on one graded alert, bought a minute after the alert's real time. An alert whose price
    history couldn't be read counts as the whole $50 lost (the lab's cautious choice)."""
    graded = alert.get("graded_ts") is not None and alert.get("runner") is not None
    row = {"moment": (alert["alert_ts"] - alert["created"]) / 60, "label_status": "graded" if graded else "none",
           "runner": alert.get("runner"), "meta_entry_sol": alert.get("entry_sol"), "meta_p24_x": alert.get("p24_x"),
           "mins_to_10x": alert.get("mins_to_10x"), "meta_migrated_s": migrated_s,
           "meta_sol_usd": alert.get("sol_usd")}
    try:
        return paper_trade(row, fallback_sol_usd=fallback_sol_usd)["pnl_usd"]
    except ValueError:                                     # no SOL price at all
        return None


def verdicts(alerts):
    """Alerts with a verdict: graded, or given up on ("no price data", "history incomplete"). "Not alertable" (no
    trade at all by the alert time) is left out, as in the lab -- but counted on the card."""
    return [a for a in alerts if a.get("graded_ts") is not None and a.get("grade_note") != "not alertable"]


def judge(alerts, base, migrated=None, fallback_sol_usd=None, luck_limit=LUCK_P):
    """The bar on a list of alerts (oldest first). Counts only alerts with a grade (or a 'no price data' verdict)."""
    migrated = migrated or {}
    done = verdicts(alerts)
    graded = [a for a in done if a.get("runner") is not None]
    runners = [a for a in graded if a["runner"] == 1]
    pnl = [paper_of(a, migrated.get(a["mint"]), fallback_sol_usd) for a in done]
    pnl = [x for x in pnl if x is not None]
    n, k = len(graded), len(runners)
    out = {"graded": n, "no_price_data": len(done) - n, "runners": k, "winning_coins": len({a["mint"] for a in runners}),
           "not_alertable": sum(1 for a in alerts if a.get("graded_ts") is not None
                                and a.get("grade_note") == "not alertable"),
           "hit": k / n if n else None, "base": base, "paper_usd": round(sum(pnl), 2), "lottery": lottery(pnl),
           "luck_p": luck_p(n, k, base)}
    fails = []
    if out["hit"] is None or out["hit"] < BAR_HIT:
        fails.append("fewer than 1 runner in 20")
    if out["paper_usd"] < 0:
        fails.append("the paper test loses money")
    if out["winning_coins"] < BAR_RUNNERS:
        fails.append("fewer than 3 different winning coins")
    if out["luck_p"] is None or out["luck_p"] >= luck_limit:
        fails.append("could be luck")
    if out["lottery"]:
        fails.append("a lottery (two coins make most of the money)")
    out["passes"], out["fails"] = not fails, fails
    return out


def idea_card(try_id, alerts, base, migrated=None, fallback_sol_usd=None, luck_limit=LUCK_P, freeze=None):
    """One idea: all its alerts, the bar on all of them, on the latest PROVEN_MIN and on each half, and its status."""
    alerts = sorted(alerts, key=lambda a: a["alert_ts"])

    def j(xs):
        return judge(xs, base, migrated, fallback_sol_usd, luck_limit)

    done = verdicts(alerts)
    half = len(done) // 2
    every, latest, older, newer = j(alerts), j(done[-PROVEN_MIN:]), j(done[:half]), j(done[half:])
    parts = (("", every), (f"on the latest {PROVEN_MIN}: ", latest), ("in the older half: ", older),
             ("in the newer half: ", newer))
    failing = [(name, p) for name, p in parts if not p["passes"]]
    if every["graded"] < PROVEN_MIN:
        status, why = "Unproven", f"{every['graded']}/{PROVEN_MIN} alerts graded so far -- too early to judge"
    elif not failing:
        status, why = "Proven", (f"passes the bar on all {every['graded']} graded alerts, on the latest {PROVEN_MIN} "
                                 f"and on each half")
    else:
        name, p = failing[0]
        status, why = "Unproven", "below the bar " + name + "; ".join(p["fails"])
    return {"try": try_id, "freeze": freeze, "alerts": len(alerts), "status": status, "why": why, "all": every,
            "latest": latest, "older": older, "newer": newer, "base_from": "the lab's learn period"}


def build(alerts, live, freezes, migrated=None, now=None, fallback_sol_usd=None, luck_tries=None):
    """The whole scorecard. alerts: AlertBook rows; live: live.json dict or None; freezes: {freeze id: {try id: freeze
    entry}}. An idea is one freeze's try: the same try id in another freeze is a different idea (and the same coin may
    be alerted once per freeze), so they are never mixed. Totals cover the live ideas; "today" is this PC's day.
    luck_tries: how many ideas share the luck limit when that is more than the live ones (practice: every try of every
    version so far)."""
    now = now or time.time()
    chosen = (live or {}).get("tries") or []
    live_fid = (live or {}).get("freeze")
    if not live or not chosen:
        overall, why = "Nothing has passed the bar yet", "no idea is live, so there are no new alerts"
    else:
        overall, why = "Unproven", f"no live idea has {PROVEN_MIN} graded alerts that pass the bar"
    by_idea = {}
    for a in alerts:
        by_idea.setdefault((a["freeze_id"], a["try_id"]), []).append(a)
    keys = set(by_idea) | ({(live_fid, t) for t in chosen} if live_fid else set())
    luck_limit = LUCK_P / max(1, len(chosen), luck_tries or 0)
    ideas = []
    for fid, tid in sorted(keys, key=lambda k: (not (k[0] == live_fid and k[1] in chosen), str(k[0]), k[1])):
        base = ((((freezes or {}).get(fid) or {}).get(tid) or {}).get("learn") or {}).get("base")
        card = idea_card(tid, by_idea.get((fid, tid), []), base, migrated, fallback_sol_usd, luck_limit, freeze=fid)
        card["live"] = fid == live_fid and tid in chosen
        ideas.append(card)
    live_cards = [c for c in ideas if c["live"]]
    if any(c["status"] == "Proven" for c in live_cards):
        overall, why = "Proven", f"at least one live idea passes the bar on {PROVEN_MIN}+ graded alerts"
    today = datetime.fromtimestamp(now).date()
    return {"status": overall, "why": why, "freeze": live_fid, "ideas": ideas, "now": now,
            "alerts_total": len(alerts),
            "alerts_today": sum(1 for a in alerts if datetime.fromtimestamp(a["alert_ts"]).date() == today),
            "graded_total": sum(c["all"]["graded"] for c in live_cards),
            "runners_total": sum(c["all"]["runners"] for c in live_cards),
            "paper_usd": round(sum(c["all"]["paper_usd"] for c in live_cards), 2),
            "luck_limit": luck_limit, "proven_min": PROVEN_MIN}


def _one_in(graded, runners):
    """The N of '1 in N': one decimal below 100 (a whole N keeps no '.0'), whole numbers from 100 up. Rounded up, never
    down, so 1 runner in 20.5 (or 20.04) never prints as '1 in 20' next to the bar's 'fewer than 1 runner in 20'."""
    if graded < 100 * runners:
        tenths = -(-10 * graded // runners)                 # whole-number maths: no float rounding at the edges
        return f"{tenths // 10}.{tenths % 10}".removesuffix(".0")
    return str(-(-graded // runners))


def text(card):
    """One line for the morning report (live ideas only; the paper test is not real money)."""
    live = [c for c in card["ideas"] if c["live"]]
    if not live:
        old = card["alerts_total"]
        return (f"Runner radar: {card['status']} -- no idea is live"
                + (f" ({old} older alert(s) from ideas no longer live)." if old else ", no alerts."))
    g, r = card["graded_total"], card["runners_total"]
    hit = f"1 in {_one_in(g, r)}" if r else "none"
    early = " -- too early to judge, each idea needs %d" % PROVEN_MIN if all(
        c["all"]["graded"] < PROVEN_MIN for c in live) else ""
    return (f"Runner radar: {card['status']} ({len(live)} idea(s) live; {card['alerts_today']} alert(s) today, "
            f"{card['alerts_total']} in all; {g} graded{early}; runners {r} ({hit}); $50 paper test, no real money: "
            f"${card['paper_usd']:+,.0f}).")


def load(data_dir, lab_dir, now=None):
    """Read everything the scorecard needs, read-only: alerts.db, live.json, the freezes, the coins' graduation times.
    (Practice picks have their own card: tracker/practice.py card().)"""
    data_dir, lab_dir = Path(data_dir), Path(lab_dir)
    alerts = []
    if (data_dir / "alerts.db").exists():
        db = _ro(data_dir / "alerts.db")
        try:
            alerts = [dict(r) for r in db.execute(f"SELECT {', '.join(CARD_COLS)} FROM alerts ORDER BY alert_ts")]
        finally:
            db.close()
    live = None
    try:
        live = json.loads((lab_dir / "live.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    if not isinstance(live, dict) or not isinstance(live.get("tries") or [], list):
        live = None                                        # a damaged live.json: nothing live
    freezes = {}
    live_fid = (live or {}).get("freeze")
    for fid in {a["freeze_id"] for a in alerts} | ({live_fid} if live_fid else set()):
        try:                                               # each idea is judged against its own freeze's base
            fr = json.loads((lab_dir / str(fid) / "freeze.json").read_text(encoding="utf-8"))
            freezes[fid] = {t["try"]: t for t in fr.get("tries", []) if isinstance(t, dict) and "try" in t}
        except (OSError, ValueError, TypeError, AttributeError):
            pass
    migrated = migrated_of(data_dir, {a["mint"] for a in alerts})
    sol = sorted(a["sol_usd"] for a in alerts if a.get("sol_usd"))
    return build(alerts, live, freezes, migrated, now, sol[len(sol) // 2] if sol else None)


def migrated_of(data_dir, mints):
    """{mint: seconds from launch to graduation} for these coins that graduated, read-only from tracker.db."""
    data_dir, mints = Path(data_dir), sorted(mints)
    migrated = {}
    if mints and (data_dir / "tracker.db").exists():
        db = _ro(data_dir / "tracker.db")
        try:
            for i in range(0, len(mints), 500):
                chunk = mints[i:i + 500]
                for m, created, mig in db.execute(f"SELECT mint, created, migrated FROM coins WHERE mint IN "
                                                  f"({','.join('?' * len(chunk))})", chunk):
                    if mig is not None:
                        migrated[m] = mig - created
        finally:
            db.close()
    return migrated
