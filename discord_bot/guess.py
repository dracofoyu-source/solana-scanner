"""The "how far" guess on Running-now posts (owner, 26 Oct: "i just want it to guess im not asking for it to be perfect").
Pure: no I/O.

Research (research/callouts/reach, project files callout-reach/guess): the peak after a post is nearly unpredictable at
post time, so the line only tilts between two groups and says how often similar past posts reached 2x. Every number
is the bot's own tracked best (the same "best" its MC-line edits and /stats report), not candle highs. Odds are rounded
DOWN to a friendly "1 in N" so a card never claims more than the 17-25 Oct record. Backtest (fit 17-21, test 22-25 Oct):
grouped by the tracker snapshot's 1 h change the cards said 1 in 4 / 1 in 5 and posts reached 2x 27.7% / 17.4%;
grouped by an estimate of the live 1 h change this code uses they'd have said 1 in 4 / 1 in 4 and posts reached
30.9% / 17.0% -- plain posts fell short of their odds both ways. About half reached the guess. Re-check from the
kv guess:<message_id> logs.
Review 26 Oct (before shipping): plain posts reached 2x 17.0-17.4% in the held-out window, so "1 in 5" (20%) overstated
them; plain now shows the held-out share, 1 in 6. Hint keeps 1 in 4 (held out 27.7-30.9%).
2 Nov (research/callouts/guess_one_line; the "Predict how far callouts run" forward check): by candle highs the two
groups reach 2x equally often -- the split came from the bot's own tracking (frozen curve prices hide curve coins'
runs), and the frozen-pair fix doesn't close it. So every post shows one line: the bot's tracked best on 1,786
study-population posts 17-31 Oct, median 1.19x, 23.3% reached 2x -> "peaks ~1.2x · 1 in 5". The group is still
worked out and logged with the line (kv guess:<message_id>) so the split can be re-tested.
"""
from discord_bot.score import _f

VERSION = "2026-11-02"                   # logged with every post (kv guess:<message_id>) so the line shown can be scored
HINT_MC = 50_000                        # call MC at or above this: the "hint" group
HINT_H1 = 250.0                         # or a 1 h rise under this %: the "hint" group
FRACTIONS = (3, 4, 5, 6, 8, 10, 12, 15, 20, 30)
# Until 2 Nov the groups had their own rows (hint 1.3x / 28.9%, plain 1.1x / 17%; fitted on 1,217 matured posts 17-25
# Oct). Since 2 Nov both show the same row: the bot's tracked best on 1,786 study-population posts 17-31 Oct, median
# 1.19x, 23.3% reached 2x (rounded down: 1 in 5).
ONE_ROW = {"peak": 1.2, "p2": 0.233}
TABLE = {"hint": ONE_ROW, "plain": ONE_ROW}


def group(mc, h1):
    """"hint" (MC $50K+ or 1 h rise under +250%) or "plain". A missing or unreadable number gives no hint."""
    mc, h1 = _f(mc), _f(h1)
    return "hint" if (mc is not None and mc >= HINT_MC) or (h1 is not None and h1 < HINT_H1) else "plain"


def one_in(p):
    """The largest friendly "1 in N" that doesn't overstate p (rounded DOWN); None under 1 in 30."""
    p = _f(p)
    if p is None:
        return None
    return next((n for n in FRACTIONS if 1 / n <= p + 1e-12), None)


def for_post(mc, h1, px, table=None):
    """-> {"group", "peak", "one_in", "line", "v"} for a Running-now post, or None without a readable market cap and
    price: a post without a price isn't tracked, so its guess could never be checked."""
    if not (_f(mc) or 0) > 0 or not (_f(px) or 0) > 0:     # no readable, positive market cap and price: no line
        return None
    g = group(mc, h1)
    row = (table or TABLE)[g]
    n = one_in(row["p2"])
    line = f"Guess: peaks ~{row['peak']:.1f}x" + (f" · 1 in {n} posts like this reached 2x" if n else "")
    return {"group": g, "peak": row["peak"], "one_in": n, "line": line, "v": VERSION}
