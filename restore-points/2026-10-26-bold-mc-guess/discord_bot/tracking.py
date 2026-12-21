"""Result tracking (owner, 16 Oct): every Running-now post is followed for 24 h against its reference price. Since
23 Oct (owner: "instead of it spamming ... show the mc change beside the original post") there are no replies: the
post's own first line shows MC at the post -> now, edited when the MC moved SHOW_MOVE since it was last shown, at
2x / 3x / 5x / 10x and -50% (recorded once each, for /stats), and with the 24 h result. /stats adds up every post,
losses included. Pure functions; Runner.track feeds them prices every 5 minutes."""
import statistics

from discord_bot import texts

MILESTONES = (2, 3, 5, 10)
DAY_S = 86400
TRACK_S = 300
GRACE_S = 900          # a check later than 24 h + 15 min (PC asleep, bot off) is not the 24 h result
SHOW_MOVE = 0.10       # edit the post when its MC moved 10% since the line was last written (fewer Discord edits)
BANDS = ("good", "ok", "weak",                                   # Good/OK/Weak by 1 h volume vs MC, 24 Oct on
         "Strong", "Good", "OK", "Weak",                             # the 1-10 rating, 20-24 Oct
         "STRONG", "MIXED", "WEAK", "PARTIAL")                       # the old 0-100 score, before 20 Oct


def check(row, px, now):
    """One price check for one tracked post -> (updates for the state row, the post's new MC line or None). A price
    seen after the 24 h window (bot was off) earns no milestone and is not the result: the last price seen in time is,
    and the line says so."""
    hit = {h for h in (row.get("hit") or "").split(",") if h}
    ref = row.get("ref_px")
    late = now - row["posted"] > DAY_S + GRACE_S
    ratio = px / ref if px and ref and not late else None
    updates, line = {"checked": now}, None
    best = row.get("best")
    if ratio is not None:
        best = max(best or 0.0, ratio)
        updates.update(last=ratio, best=best)
        marks = {str(m) for m in MILESTONES if ratio >= m} | ({"-50"} if ratio <= 0.5 else set())
        new = marks - hit
        hit |= marks
        updates["hit"] = ",".join(sorted(hit))
        shown = row.get("shown")
        if new or not shown or abs(ratio / shown - 1) >= SHOW_MOVE:
            line = texts.mc_now(row.get("ref_mc"), ratio, best)
            updates["shown"] = ratio
    if now - row["posted"] >= DAY_S:
        last = ratio if ratio is not None else row.get("last")
        updates.update(done=1, final=last, late=int(late))
        line = texts.mc_day(row.get("ref_mc"), last, best, fresh=ratio is not None, late=late)
    return updates, line


def _block(rows):
    done = [r for r in rows if r.get("done")]
    finals = [(r["final"] - 1) * 100 for r in done if r.get("final") is not None]

    def share(tag):
        return round(100 * sum(1 for r in done if tag in (r.get("hit") or "").split(",")) / len(done)) if done else None
    return {"posts": len(rows), "finished": len(done), "open": len(rows) - len(done), "x2": share("2"),
            "x5": share("5"), "x10": share("10"), "drop50": share("-50"),
            "median": statistics.median(finals) if finals else None, "with_price": len(finals),
            "no_price": sum(1 for r in done if r.get("final") is None),
            "late": sum(1 for r in done if r.get("late"))}


def stats(rows, now):
    """Last 7 days, all time, and per score band. Shares are of posts whose 24 h is over (finished)."""
    week = [r for r in rows if r["posted"] >= now - 7 * DAY_S]
    return {"week": _block(week), "all": _block(rows),
            "bands": {b: _block([r for r in rows if r.get("band") == b]) for b in BANDS}}
