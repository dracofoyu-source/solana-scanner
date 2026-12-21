"""Result tracking (owner, 16 Oct): every Running-now post is followed for 24 h against its reference price. Replies
under the post, once each: 2x / 3x / 5x / 10x, a -50% drop, and the 24 h result. /stats adds up every post, losses
included. Pure functions; Runner.track feeds them prices every 5 minutes."""
import statistics

from discord_bot import texts

MILESTONES = (2, 3, 5, 10)
DAY_S = 86400
TRACK_S = 300
GRACE_S = 900          # a check later than 24 h + 15 min (PC asleep, bot off) is not the 24 h result
BANDS = ("Strong", "Good", "OK", "Weak", "STRONG", "MIXED", "WEAK", "PARTIAL")   # 1-10 rating from 20 Oct; old 0-100 bands before


def check(row, px, now):
    """One price check for one tracked post -> (updates for the state row, reply texts). A price seen after the 24 h
    window (bot was off) earns no milestone and is not the result: the last price seen in time is, and the reply says
    so -- the public record must not claim what the bot didn't see."""
    hit = {h for h in (row.get("hit") or "").split(",") if h}
    ref = row.get("ref_px")
    late = now - row["posted"] > DAY_S + GRACE_S
    ratio = px / ref if px and ref and not late else None
    updates, replies = {"checked": now}, []
    best = row.get("best")
    if ratio is not None:
        best = max(best or 0.0, ratio)
        updates.update(last=ratio, best=best)
        new = [m for m in MILESTONES if ratio >= m and str(m) not in hit]
        if new:
            hit |= {str(m) for m in MILESTONES if ratio >= m}
            replies.append(texts.milestone_reply(max(new), ref, px, row.get("ref_mc")))
        if ratio <= 0.5 and "-50" not in hit:
            hit.add("-50")
            replies.append(texts.drop_reply(ref, px, row.get("ref_mc")))
        updates["hit"] = ",".join(sorted(hit))
    if now - row["posted"] >= DAY_S:
        last = ratio if ratio is not None else row.get("last")
        updates.update(done=1, final=last, late=int(late))
        replies.append(texts.day_reply(last, best, fresh=ratio is not None, late=late))
    return updates, replies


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
