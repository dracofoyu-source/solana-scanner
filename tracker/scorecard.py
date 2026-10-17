"""Stage 3: the honest scorecard of the live alerts -- the same bar the lab used, on alerts graded 24 h after they were
written. Light on purpose (json, sqlite, math): the tracker's API serves it without loading pandas or scikit-learn.

Per live idea: alerts written, graded, runners, hit rate against the idea's base rate in the lab, the $50 paper test
at the alert's real time, a lottery mark and an exact "could it be luck" test. Status:
- "Nothing has passed the bar yet": no idea is live (live.json missing or empty).
- "Unproven": fewer than PROVEN_MIN graded alerts, or below the bar on all of them or on the latest PROVEN_MIN.
- "Proven": at least PROVEN_MIN graded, and both all of them and the latest PROVEN_MIN pass the bar (>= 1 runner in 20,
  paper test not losing, >= 3 different winning coins, not luck, not a lottery). Nothing here trades.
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


def judge(alerts, base, migrated=None, fallback_sol_usd=None):
    """The bar on a list of alerts (oldest first). Counts only alerts with a grade (or a 'no price data' verdict)."""
    migrated = migrated or {}
    done = [a for a in alerts if a.get("graded_ts") is not None and a.get("grade_note") != "not alertable"]
    graded = [a for a in done if a.get("runner") is not None]
    runners = [a for a in graded if a["runner"] == 1]
    pnl = [paper_of(a, migrated.get(a["mint"]), fallback_sol_usd) for a in done]
    pnl = [x for x in pnl if x is not None]
    n, k = len(graded), len(runners)
    out = {"graded": n, "no_price_data": len(done) - n, "runners": k, "winning_coins": len({a["mint"] for a in runners}),
           "hit": k / n if n else None, "base": base, "paper_usd": round(sum(pnl), 2), "lottery": lottery(pnl),
           "luck_p": luck_p(n, k, base)}
    fails = []
    if out["hit"] is None or out["hit"] < BAR_HIT:
        fails.append("fewer than 1 runner in 20")
    if out["paper_usd"] < 0:
        fails.append("the paper test loses money")
    if out["winning_coins"] < BAR_RUNNERS:
        fails.append("fewer than 3 different winning coins")
    if out["luck_p"] is None or out["luck_p"] >= LUCK_P:
        fails.append("could be luck")
    if out["lottery"]:
        fails.append("a lottery (two coins make most of the money)")
    out["passes"], out["fails"] = not fails, fails
    return out


def idea_card(try_id, alerts, base, migrated=None, fallback_sol_usd=None):
    """One live idea: all its alerts, the bar on all graded ones and on the latest PROVEN_MIN, and its status."""
    alerts = sorted(alerts, key=lambda a: a["alert_ts"])
    every = judge(alerts, base, migrated, fallback_sol_usd)
    done = [a for a in alerts if a.get("graded_ts") is not None and a.get("runner") is not None]
    latest = judge(done[-PROVEN_MIN:], base, migrated, fallback_sol_usd)
    if every["graded"] < PROVEN_MIN:
        status, why = "Unproven", f"{every['graded']}/{PROVEN_MIN} alerts graded so far"
    elif every["passes"] and latest["passes"]:
        status, why = "Proven", f"passes the bar on all {every['graded']} graded alerts and on the latest {PROVEN_MIN}"
    else:
        status, why = "Unproven", "below the bar: " + "; ".join(every["fails"] or latest["fails"])
    return {"try": try_id, "alerts": len(alerts), "status": status, "why": why, "all": every, "latest": latest}


def build(alerts, live, freeze_tries, migrated=None, now=None, fallback_sol_usd=None):
    """The whole scorecard. alerts: AlertBook rows; live: live.json dict or None; freeze_tries: {try id: freeze entry}."""
    now = now or time.time()
    chosen = (live or {}).get("tries") or []
    if not live or not chosen:
        overall, why = "Nothing has passed the bar yet", "no idea is live, so there are no alerts"
    else:
        overall, why = "Unproven", "no idea has 200 graded alerts that pass the bar"
    by_try = {}
    for a in alerts:
        by_try.setdefault(a["try_id"], []).append(a)
    ideas = []
    for tid in sorted(set(chosen) | set(by_try)):
        base = ((freeze_tries.get(tid) or {}).get("learn") or {}).get("base")
        card = idea_card(tid, by_try.get(tid, []), base, migrated, fallback_sol_usd)
        card["live"] = tid in chosen
        ideas.append(card)
    if any(c["status"] == "Proven" and c["live"] for c in ideas):
        overall, why = "Proven", "at least one live idea passes the bar on 200+ graded alerts"
    today = datetime.fromtimestamp(now).date()
    return {"status": overall, "why": why, "freeze": (live or {}).get("freeze"), "ideas": ideas, "now": now,
            "alerts_total": len(alerts),
            "alerts_today": sum(1 for a in alerts if datetime.fromtimestamp(a["alert_ts"]).date() == today),
            "graded_total": sum(c["all"]["graded"] for c in ideas),
            "runners_total": sum(c["all"]["runners"] for c in ideas), "proven_min": PROVEN_MIN}


def text(card):
    """One line for the morning report."""
    if card["status"] == "Nothing has passed the bar yet":
        return f"Runner radar: {card['status']} -- no alerts."
    g, r = card["graded_total"], card["runners_total"]
    hit = f"1 in {round(g / r)}" if r else "none"
    live = sum(1 for c in card["ideas"] if c["live"])
    return (f"Runner radar: {card['status']} ({live} idea(s) live; {card['alerts_today']} alert(s) today, "
            f"{card['alerts_total']} in all; {g} graded, runners {r} ({hit}); paper "
            f"${sum(c['all']['paper_usd'] for c in card['ideas']):+,.0f}).")


def load(data_dir, lab_dir, now=None):
    """Read everything the scorecard needs, read-only: alerts.db, live.json, the freeze, the coins' graduation times."""
    data_dir, lab_dir = Path(data_dir), Path(lab_dir)
    alerts = []
    if (data_dir / "alerts.db").exists():
        db = _ro(data_dir / "alerts.db")
        try:
            alerts = [dict(r) for r in db.execute("SELECT * FROM alerts ORDER BY alert_ts")]
        finally:
            db.close()
    live = None
    try:
        live = json.loads((lab_dir / "live.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    freeze_tries = {}
    fid = (live or {}).get("freeze")
    if fid:
        try:
            fr = json.loads((lab_dir / fid / "freeze.json").read_text(encoding="utf-8"))
            freeze_tries = {t["try"]: t for t in fr.get("tries", [])}
        except (OSError, ValueError):
            pass
    migrated = {}
    mints = sorted({a["mint"] for a in alerts})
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
    sol = sorted(a["sol_usd"] for a in alerts if a.get("sol_usd"))
    return build(alerts, live, freeze_tries, migrated, now, sol[len(sol) // 2] if sol else None)
