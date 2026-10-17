"""The bot's fixed texts and formatting helpers. The coin card itself is tested in test_discord_cards.py."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from tests._t import run
from discord_bot import texts


def test_labels_and_no_brands():
    assert texts.LABEL_RUNNING == "Already moving -- not a prediction. Not financial advice. No auto-trading."
    assert texts.LABEL_SCAN == "Information, not a prediction. Not financial advice."
    for t in (texts.NOTICE_USE_SCAN, texts.PIN_BASIC, texts.PIN_PREMIUM, texts.DESC_SCORE, texts.NO_FLAGS,
              texts.NOTE_TRADES, texts.NOTE_WALLETS, texts.STATS_DESC, texts.VERIFY_MESSAGE,
              texts.milestone_reply(2, 1e-5, 2e-5), texts.drop_reply(1e-5, 4e-6), texts.day_reply(0.5, 1.2),
              texts.milestone_reply(2, 1e-5, 2e-5, 9e3), texts.drop_reply(1e-5, 4e-6, 9e3)):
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


def test_replies_read_plainly():
    # market cap, not price (owner, 16 Oct): MC at the post x the price change since
    assert texts.milestone_reply(5, 0.00001, 0.00005, 12_000) == \
        "\U0001f680 **5x** since this post: MC $12.0K → $60.0K. Not financial advice."
    assert texts.drop_reply(0.00001418, 0.00000701, 12_000) == \
        "\U0001f4c9 **Down 50%** since this post: MC $12.0K → $5.9K."
    # no MC recorded (missing from DexScreener): no numbers -- never a price (owner, 16 Oct)
    assert texts.milestone_reply(5, 0.00001, 0.00005) == "\U0001f680 **5x** since this post. Not financial advice."
    assert texts.drop_reply(1.0, 0.5) == texts.drop_reply(1.0, 0.5, 0) == "\U0001f4c9 **Down 50%** since this post."
    assert "24 h result: -50%" in texts.day_reply(0.5, 1.2) and "+20%" in texts.day_reply(0.5, 1.2)


def test_no_prices_anywhere():
    # owner, 16 Oct: "remove the price on everything" -- market cap only
    for t in (texts.NOT_FOUND, texts.STATS_DESC, texts.milestone_reply(2, 1e-5, 2e-5), texts.drop_reply(1e-5, 4e-6),
              texts.milestone_reply(2, 1e-5, 2e-5, 9e3), texts.drop_reply(1e-5, 4e-6, 9e3), texts.day_reply(None, None),
              texts.day_reply(None, None, late=True), texts.day_reply(0.5, 1.2, fresh=False),
              texts.day_reply(0.5, 1.2, late=True)):
        assert "price" not in t.lower() and "$0.0" not in t, t
    assert not hasattr(texts, "price")                                         # the price formatter is gone


if __name__ == "__main__": run(globals())
