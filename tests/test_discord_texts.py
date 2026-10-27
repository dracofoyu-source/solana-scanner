"""The bot's fixed texts and formatting helpers. The coin card itself is tested in test_discord_cards.py."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from tests._t import run
from discord_bot import texts


def test_labels_and_no_brands():
    assert texts.LABEL_RUNNING == "Already moving -- not a prediction. Not financial advice. No auto-trading."
    assert texts.LABEL_SCAN == "Information, not a prediction. Not financial advice."
    for t in (texts.NOTICE_USE_SCAN, texts.PIN_BASIC, texts.PIN_PREMIUM, texts.DESC_SCORE, texts.NO_FLAGS,
              texts.NOTE_TRADES, texts.NOTE_WALLETS, texts.STATS_DESC, texts.VERIFY_MESSAGE,
              texts.mc_now(9e3, 2.0, 2.0), texts.mc_day(9e3, 0.5, 1.2)):
        assert not [w for w in texts.BANNED_WORDS if w in t.lower()], t
    assert texts.NOTICE_USE_SCAN == "Please post coin addresses in #coin-scan"
    assert "No proven callouts yet" in texts.PIN_PREMIUM and "not predictions" in texts.PIN_BASIC.lower()
    assert texts.BANNED_WORDS == ("gmgn", "pump.fun", "dexscreener", "kyberswap", "honeypot", "http", "rugcheck")
    assert "rugcheck" not in texts.clean_name("RugCheck verified!").lower()  # the safety source is never named
    assert "not a forecast" in texts.DESC_SCORE and "doesn't mean none exist" in texts.NO_FLAGS


def test_number_helpers():
    assert texts.money(950) == "$950" and texts.money(2_500_000) == "$2.5M" and texts.money(None) == "n/a"
    assert texts.pct(-12.34) == "-12%" and texts.pct(None) == "n/a" and texts.pct(1274) == "+1,274%"
    assert texts.age(23.5) == "23 min" and texts.age(90) == "1.5 h" and texts.age(None) == "n/a"


def test_hostile_names_cleaned():
    evil = "GMGN claim http://free-sol.xyz now!!\n@everyone **FREE**"
    name = texts.clean_name(evil)
    assert not [w for w in texts.BANNED_WORDS if w in name.lower()] and not set("[]*_`~|>\n@") & set(name)
    assert len(name) <= 32 and texts.clean_name("") == "Unnamed coin" and texts.clean_name("Salute Face") == "Salute Face"


def test_mc_line_swaps_the_cards_market_cap():
    """The post's first line "**MC $33.0K** · Liq $8.3K · Age 20 min": only its MC part changes, every later edit too,
    and it stays bold (owner, 26 Oct). A post from before the bold turns bold at its next edit."""
    desc = "**MC $33.0K** · Liq $8.3K · Age 20 min\nBundles: 54% of supply in launch blocks (10 wallets)"
    once = texts.with_mc_line(desc, "MC $33.0K → $16.5K (-50%)")
    assert once == ("**MC $33.0K → $16.5K (-50%)** · Liq $8.3K · Age 20 min\n"
                    "Bundles: 54% of supply in launch blocks (10 wallets)")
    twice = texts.with_mc_line(once, "MC $33.0K → $66.0K (+100%, best 2.0x)")
    assert twice == ("**MC $33.0K → $66.0K (+100%, best 2.0x)** · Liq $8.3K · Age 20 min\n"
                     "Bundles: 54% of supply in launch blocks (10 wallets)")
    old = texts.with_mc_line("MC $33.0K · Liq $8.3K · Age 20 min", "MC $33.0K → $16.5K (-50%)")
    assert old == "**MC $33.0K → $16.5K (-50%)** · Liq $8.3K · Age 20 min"      # a pre-bold post: bold from now on
    assert texts.with_mc_line("An older card", "MC x") == "**MC x**\nAn older card"   # no MC line: put it on top
    assert texts.with_mc_line("", "MC x") == texts.with_mc_line(None, "MC x") == "**MC x**"
    assert texts.bold("**x**") == "**x**" and texts.bold("x") == "**x**"           # never doubled


def test_no_prices_anywhere():
    # owner, 16 Oct: "remove the price on everything" -- market cap only
    for t in (texts.NOT_FOUND, texts.STATS_DESC, texts.mc_now(9e3, 0.4), texts.mc_now(None, 2.0, 2.0),
              texts.mc_day(9e3, 0.5, 1.2), texts.mc_day(None, None, None), texts.mc_day(9e3, None, None, late=True),
              texts.mc_day(9e3, 0.5, 1.2, fresh=False), texts.mc_day(9e3, 0.5, 1.2, late=True)):
        assert "price" not in t.lower() and "$0.0" not in t, t
    assert not hasattr(texts, "price")                                         # the price formatter is gone
    assert not hasattr(texts, "milestone_reply") and not hasattr(texts, "drop_reply")   # no reply spam (23 Oct)


if __name__ == "__main__": run(globals())
