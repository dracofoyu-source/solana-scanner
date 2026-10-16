import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from tests._t import run
from discord_bot import texts

PUMP = "E9uTKRzemitCqHivuL4d4MiRtY3hYUMrGTbJpEuXpump"
COIN = {"mint": PUMP, "symbol": "SALUTE", "name": "Salute Face", "age_min": 23.5, "mc": 42649.36, "change_h1": 1274,
        "change_m5": None, "vol_h1": 16128.57, "graduated": True}
TRACKER = {"known": True, "mint": PUMP, "name": "Salute Face", "symbol": "SALUTE", "created": 1792160000.0,
           "age_min": 30.0, "instant": False, "graduated_at": 1792160900.0, "peak_m5": 120, "last_m5": 40,
           "last_h1": 300, "dead": False, "trades_saved": 120, "snapshots": 5, "graded": 0, "grades": []}
DEX = {"name": "Salute Face", "symbol": "SALUTE", "dex": "pumpswap", "mc": 42649.36, "fdv": 42649.36, "liq": 15000.0,
       "vol": {"h1": 16128.57}, "chg": {"m5": -3.5, "h1": 1274}, "pc": 1792160050000, "web": 1,
       "soc": ["twitter", "telegram"]}


def text_of(embed):
    return " ".join([embed["title"], embed["footer"]] + [f"{n} {v}" for n, v in embed["fields"]])


def test_texts_have_labels_and_no_brands():
    posts = [texts.running_post(COIN), texts.scan_reply(PUMP, TRACKER, DEX, ["graduated"]),
             texts.scan_reply(PUMP, None, None, ["Not a coin I can find (it may be a wallet address, or too new for price data yet)."])]
    assert posts[0]["footer"] == texts.LABEL_RUNNING == "Already moving -- not a prediction. Not financial advice."
    assert posts[1]["footer"] == posts[2]["footer"] == texts.LABEL_SCAN == "Information, not a prediction. Not financial advice."
    for p in posts:
        assert ("Contract address", PUMP) in p["fields"]
        low = text_of(p).lower()
        assert not [w for w in texts.BANNED_WORDS if w in low], low
    for t in (texts.NOTICE_USE_SCAN, texts.PIN_BASIC, texts.PIN_PREMIUM):
        assert not [w for w in texts.BANNED_WORDS if w in t.lower()]
    assert texts.NOTICE_USE_SCAN == "Please post coin addresses in #coin-scan"
    assert "No proven callouts yet" in texts.PIN_PREMIUM and "not predictions" in texts.PIN_BASIC.lower()
    assert texts.BANNED_WORDS == ("gmgn", "pump.fun", "dexscreener", "kyberswap", "honeypot", "http")


def test_running_post_numbers():
    f = dict(texts.running_post(COIN)["fields"])
    assert f["Market cap"] == "$42.6K" and f["1h change"] == "+1,274%" and f["1h volume"] == "$16.1K"
    assert f["Age"] == "23 min" and f["Graduated"] == "yes"
    assert texts.money(950) == "$950" and texts.money(2_500_000) == "$2.5M" and texts.money(None) == "n/a"
    assert texts.pct(-12.34) == "-12%" and texts.pct(None) == "n/a"


def test_scan_reply_content():
    f = dict(texts.scan_reply(PUMP, TRACKER, DEX, ["graduated"])["fields"])
    assert f["Market cap"] == "$42.6K" and f["Liquidity"] == "$15.0K" and f["5m change"] == "-4%"
    assert f["Socials"] == "2" and f["Website"] == "yes" and f["Notes"] == "graduated"
    assert "runner" not in text_of(texts.scan_reply(PUMP, TRACKER, DEX, [])).lower()   # never outcomes


def test_hostile_names_cleaned():
    evil = dict(COIN, name="GMGN claim http://free-sol.xyz now!!\n@everyone **FREE**", symbol="[x](http://a.b)")
    for e in (texts.running_post(evil), texts.scan_reply(PUMP, None, dict(DEX, name=evil["name"], symbol=evil["symbol"]), [])):
        title = e["title"].lower()
        assert not [w for w in texts.BANNED_WORDS if w in title], title
        assert not set("[]*_`~|>\n@") & set(e["title"]) and len(e["title"]) <= 64, e["title"]   # "($SYM)" is ours
    assert texts.clean_name("") == "Unnamed coin" and texts.clean_name("Salute Face") == "Salute Face"


def test_scan_shows_graduation_and_activity():
    f = dict(texts.scan_reply(PUMP, dict(TRACKER, graduated_at=TRACKER["created"] + 900), DEX, [], now=TRACKER["created"] + 1800)["fields"])
    assert f["Graduated"] == "yes, 15 min after launch" and f["Activity"] == "peak 120 trades / 5 min, 300 in the last hour"
    g = dict(texts.scan_reply(PUMP, dict(TRACKER, graduated_at=None), DEX, [])["fields"])
    assert g["Graduated"] == "no"


if __name__ == "__main__": run(globals())
