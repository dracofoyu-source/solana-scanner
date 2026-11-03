"""The "how far" guess line on Running-now posts (discord_bot/guess.py, owner 26 Oct): two groups, odds rounded down,
short, honest, never on anything but a post."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from tests._t import run
from discord_bot import guess, texts


def test_groups():
    """Hint group: call MC $50K+ or a 1 h rise under +250%. Missing or unreadable numbers give no hint."""
    g = guess.group
    assert [g(49_999, 400), g(50_000, 400), g(30_000, 249.9), g(30_000, 250)] == ["plain", "hint", "hint", "plain"]
    assert [g(None, 400), g(30_000, None), g("n/a", float("nan")), g(None, None)] == ["plain"] * 4
    assert g(None, 100) == "hint" and g(80_000, None) == "hint" and g("60000", "300") == "hint"


def test_odds_round_down():
    """Never more than the record: 28.9% shows as 1 in 4 (25%), 17% as 1 in 6, not 1 in 3 / 1 in 5."""
    assert guess.one_in(0.289) == 4 and guess.one_in(0.217) == 5 and guess.one_in(0.25) == 4
    assert guess.one_in(0.17) == 6
    assert guess.one_in(0.2) == 5 and guess.one_in(0.19) == 6 and guess.one_in(0.05) == 20
    assert guess.one_in(0.5) == 3 and guess.one_in(0.334) == 3 and guess.one_in(0.333) == 4
    assert guess.one_in(0.034) == 30 and guess.one_in(0.03) is None and guess.one_in(None) is None
    for p in [i / 1000 for i in range(34, 1000)]:
        assert 1 / guess.one_in(p) <= p + 1e-12                       # rounding never overstates


def test_lines():
    hint, plain = guess.for_post(60_000, 900, 0.00006), guess.for_post(30_000, 900, 0.00003)
    # since 2 Nov one line for every post; the group is still worked out and logged (kv guess:<message_id>)
    assert hint["line"] == "Guess: peaks ~1.2x · 1 in 5 posts like this reached 2x" and hint["group"] == "hint"
    assert plain["line"] == "Guess: peaks ~1.2x · 1 in 5 posts like this reached 2x" and plain["group"] == "plain"
    for mc, px in ((0, 0.001), (-5, 0.001), (50000, 0), (50000, -1), (float("nan"), 0.001)):
        assert guess.for_post(mc, 100, px) is None, (mc, px)                # no positive MC and price: no line
    assert hint["v"] == guess.VERSION and (hint["peak"], hint["one_in"]) == (1.2, 5)
    assert guess.for_post(None, 100, 0.1) is None and guess.for_post("bad", 100, 0.1) is None   # no MC: no guess
    assert guess.for_post(60_000, 100, None) is None and guess.for_post(60_000, 100, 0) is None  # no price: untracked
    rare = guess.for_post(30_000, 900, 0.00003,
                          table={"plain": {"peak": 1.0, "p2": 0.01}, "hint": {"peak": 1.2, "p2": 0.3}})
    assert rare["line"] == "Guess: peaks ~1.0x" and rare["one_in"] is None          # under 1 in 30: no odds shown
    for r in (hint, plain):
        low = r["line"].lower()
        assert len(r["line"]) <= 55 and r["line"].count("~") == 1          # "~~" would be strikethrough in Discord
        assert "price" not in low and not [w for w in texts.BANNED_WORDS if w in low]
        for word in ("will", "target", "expect", "up to", "%", "call"):
            assert word not in low, word


def test_table_matches_the_research():
    """The shipped numbers (2 Nov: one row for both groups -- the bot-tracked best on 1,786 study-population posts
    17-31 Oct, median 1.19x, 23.3% reached 2x, which rounds DOWN to 1 in 5)."""
    assert guess.TABLE == {"hint": {"peak": 1.2, "p2": 0.233}, "plain": {"peak": 1.2, "p2": 0.233}}
    assert guess.one_in(0.233) == 5 and guess.VERSION == "2026-11-02"
    assert (guess.HINT_MC, guess.HINT_H1) == (50_000, 250.0)
    assert "not a promise" in texts.LABEL_POST and texts.LABEL_POST.endswith("Not financial advice.")


if __name__ == "__main__": run(globals())
