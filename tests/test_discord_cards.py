"""The richer coin card (discord_bot/cards.py + texts.coin_card): labels, honesty lines, no brands or links, Discord's
size limits, partial scores, posts vs scans."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from tests._t import run
from discord_bot import guess, texts
from discord_bot.cards import build

PUMP = "599h3tRUnep6PeQcEaUadosDyZk3uzs173f6h8NTpump"
T = 1_800_000_000.0
D = {"name": "Playground", "symbol": "PLAY", "px": "0.00004724", "mc": 47200, "fdv": 47200, "liq": 17800,
     "dex": "pumpswap", "pc": (T - 900) * 1000,
     "tx": {"m5": {"buys": 282, "sells": 189}, "h1": {"buys": 1263, "sells": 894}},
     "vol": {"m5": 19700, "h1": 106200, "h24": 106200}, "chg": {"m5": -24, "h1": 1, "h24": 1}, "web": 1,
     "soc": ["twitter"]}
SAFE = {"mint_off": True, "freeze_off": True, "lp_locked_pct": 100, "on_curve": False, "top1": 3.2, "top10": 21.0,
        "holders": 1030, "linked": 0, "creator_pct": 0.0, "dangers": []}
FACTS = {"seen": True, "created": T - 900, "graduated_at": T - 300, "creator_launches_24h": 9, "same_name_1h": 3}


def text_of(e):
    return " ".join([e["title"], e.get("description", ""), e["footer"]] + [f"{n} {v}" for n, v in e["fields"]])


def size(e):
    return len(e["title"]) + len(e.get("description", "")) + len(e["footer"]) + sum(len(n) + len(v) for n, v in e["fields"])


def test_post_card_is_short():
    """Owner, 20 Oct: "most people dont read it. keep only necessary info": rating in the title, 4-6 short lines."""
    e, meta = build("post", PUMP, D, SAFE, "ok", FACTS, T, bundle={"wallets": 11, "supply_pct": 23.4, "sol": 8.0,
                                                                  "sol_noncreator": 7.0}, bundle_status="ok")
    assert e["title"] == "Playground ($PLAY) · 🔴 Weak"                    # 1 h vol 2.25x MC: Weak
    # owner, 23 Oct: "add the old click to copy CA for pc users" (the box), the bare address above stays for phones
    assert e["fields"] == [("Contract address", f"```\n{PUMP}\n```")]
    assert e["footer"] == texts.LABEL_POST == "Guess = how past posts like this went, not a promise. Not financial advice."
    assert e["color"] == 0xE74C3C
    lines = e["description"].split("\n")
    assert lines[:6] == ["**MC $47.2K** · Liq $17.8K · Age 15 min",
                         "Bundles: 23% of supply in launch blocks (11 wallets)",
                         "Holders 1,030 · Top 10 hold 21% · Dev holds 0%",
                         "1h +1% · 1h vol $106.2K",
                         "**Guess: peaks ~1.3x · 1 in 4 posts like this reached 2x**",   # 1 h +1%: hint (26 Oct), bold
                         "Safety: ✅ mint off · freeze off · LP burned"]
    assert lines[6:] == ["⚠️ Creator launched 9 coins in 24 h",
                         "⚠️ 3 other coins used this name or ticker in the last hour (copycats)"]
    body = text_of(e)
    assert PUMP not in e["description"] and PUMP not in e["title"]          # only in its own box
    for gone in ("Why it's here", "buys /", "not proof", "Score breakdown", "Result tracking", "No auto-trading"):
        assert gone not in body, gone
    for kind in ("post", "scan"):                                              # owner: no prices anywhere, MC only
        txt = text_of(build(kind, PUMP, D, SAFE, "ok", FACTS, T)[0])
        assert "price" not in txt.lower() and "$0.0000" not in txt, txt
    assert meta == {"ref_px": 0.00004724, "ref_mc": 47200.0, "score": None, "band": "weak",
                    "vol_mc": 106200 / 47200,                                   # what the self-tuner judges on
                    "guess": {"group": "hint", "peak": 1.3, "one_in": 4, "h1": 1.0, "v": guess.VERSION,
                              "line": "Guess: peaks ~1.3x · 1 in 4 posts like this reached 2x"}}   # logged to score it


def test_short_card_missing_parts_and_warnings():
    e, meta = build("post", PUMP, D, None, "busy", None, T)
    assert e["description"].split("\n") == ["**MC $47.2K** · Liq $17.8K · Age 15 min", "1h +1% · 1h vol $106.2K",
                                             "**Guess: peaks ~1.3x · 1 in 4 posts like this reached 2x**",
                                             "Safety: couldn't check"]
    hot, hm = build("post", PUMP, dict(D, chg={"m5": 5, "h1": 400}), None, "busy", None, T)   # under $50K, +400% in 1 h
    assert "**Guess: peaks ~1.1x · 1 in 6 posts like this reached 2x**" in hot["description"].split("\n")
    from discord_bot import cards as _cards                                  # a failing guess never stops the card
    old = _cards.guess.for_post
    _cards.guess.for_post = lambda *a: 1 / 0
    try:
        safe, sm = build("post", PUMP, D, SAFE, "ok", FACTS, T)
        assert "guess" not in sm and not any(x.startswith("Guess:") for x in safe["description"].split("\n"))
    finally:
        _cards.guess.for_post = old
    assert hm["guess"]["group"] == "plain"
    nopx, npm = build("post", PUMP, dict(D, px=None), None, "busy", None, T)      # no price: not tracked, no guess
    assert "Guess" not in nopx["description"] and "guess" not in npm and nopx["footer"] == texts.LABEL_NO_GUESS
    assert meta["band"] == "weak" and e["title"].endswith("🔴 Weak")     # the rating doesn't need the safety report
    calm, cm = build("post", PUMP, dict(D, vol={"h1": 20000}), None, "busy", None, T)
    assert cm["band"] == "good" and calm["title"].endswith("🟢 Good") and "/10" not in calm["title"]
    bad, _ = build("post", PUMP, D, dict(SAFE, mint_off=False, lp_locked_pct=10, on_curve=False), "ok", FACTS, T,
                   bundle=None, bundle_status="busy")
    lines = bad["description"].split("\n")
    assert "Bundles: couldn't check" in lines and "Safety: ⚠ mint ON · freeze off · ⚠ LP 10% locked" in lines
    assert not any("Mint authority is ON" in x for x in lines)           # already on the Safety line
    curve, _ = build("post", PUMP, D, dict(SAFE, lp_locked_pct=None, on_curve=True, freeze_off=None), "ok", FACTS, T)
    assert "Safety: mint off · ⚠ freeze n/a · launch curve" in curve["description"]
    many = dict(SAFE, top10=60, top1=30, creator_pct=20, linked=4, dangers=["a", "b", "c"])
    m, _ = build("post", PUMP, D, many, "ok", FACTS, T)
    assert sum(1 for x in m["description"].split("\n") if x.startswith("⚠️")) == texts.MAX_CARD_FLAGS
    no_liq = dict(D, liq=None)                                                # DexScreener often has no liquidity here
    gap, _ = build("post", PUMP, no_liq, dict(SAFE, liq_usd=17800), "ok", FACTS, T)
    assert gap["description"].startswith("**MC $47.2K** · Liq $17.8K")         # from the safety report


def test_rating_bands():
    """Owner OK 23 Oct: Good / OK / Weak from 1 h volume vs market cap (Good <= 0.70, Weak >= 1.60, OK between)."""
    from discord_bot.score import RATING_GOOD_VOL_MC, RATING_WEAK_VOL_MC, rating
    assert (RATING_GOOD_VOL_MC, RATING_WEAK_VOL_MC) == (0.70, 1.60)
    at = lambda v, mc=100000.0, **kw: rating(dict(D, mc=mc, fdv=mc, vol={"h1": v}, **kw))
    assert [at(v)["word"] for v in (69999, 70000, 70001, 159999, 160000, 400000)] == \
        ["Good", "Good", "OK", "OK", "Weak", "Weak"]                     # the cuts are inclusive at 0.70 and 1.60
    assert [at(v)["key"] for v in (10000, 100000, 200000)] == ["good", "ok", "weak"]
    assert at(10000)["emoji"] == "\U0001f7e2" and at(100000)["emoji"] == "\U0001f7e1" and at(200000)["emoji"] == "\U0001f534"
    assert rating(dict(D, mc=None, fdv=None))["word"] == "OK"           # no market cap: OK
    assert rating(dict(D, vol={}))["word"] == "OK"                       # no 1 h volume: OK
    assert at(10000, dex="pumpfun")["word"] == "Weak"                    # a launch-curve price nobody traded: Weak
    assert at(30000, dex="pumpfun")["word"] == "Good"                    # 0.30 of MC on the curve: backed, Good
    one = dict(D, mc=100000.0, fdv=100000.0, vol={"h1": 100000})                                # cut points can be passed
    assert rating(one, good=1.2)["word"] == "Good" and rating(one, weak=0.9)["word"] == "Weak"
    assert abs(at(50000)["vol_mc"] - 0.5) < 1e-9


def test_scan_card():
    e, meta = build("scan", PUMP, D, SAFE, "ok", {"seen": False}, T, notes=["graduated"],
                    tracker={"known": True, "peak_m5": 120, "last_h1": 300})
    f = dict(e["fields"])
    assert e["title"] == "Playground ($PLAY) · 🔴 Weak" and e["footer"] == texts.LABEL_SCAN
    assert e["description"] == texts.DESC_RATING and "not a forecast" in e["description"]
    assert "Result tracking" not in f and f["Notes"] == "graduated" and "What stands out" not in f
    assert "Guess" not in text_of(e) and "guess" not in meta     # scans can be any coin: the odds don't apply
    assert "Score breakdown" not in f and f["Contract address"] == f"```\n{PUMP}\n```"
    assert "Holders: 1,030" in f["Safety check"] and "3.2% / 21.0%" in f["Safety check"]
    assert "not seen" in f["Candle tracker"].lower() and "links not shown" in f["Socials"]
    bare, _ = build("scan", PUMP, D, None, "error", None, T, tracker={"known": True, "mint": PUMP})   # no launch time
    assert dict(bare["fields"])["Candle tracker"].startswith("Saw it launch")
    nothing, _ = build("scan", PUMP, None, None, "missing", None, T, notes=[texts.NOT_FOUND])
    assert dict(nothing["fields"]).get("Notes") == texts.NOT_FOUND and "Market" not in dict(nothing["fields"])
    assert nothing["title"] == "Unknown coin"


def test_honest_and_clean():
    for e, _ in (build("post", PUMP, D, SAFE, "ok", FACTS, T), build("scan", PUMP, D, None, "error", None, T)):
        low = text_of(e).lower()
        assert not [w for w in texts.BANNED_WORDS if w in low], low
        assert size(e) <= 6000 and all(len(v) <= 1024 and len(n) <= 256 for n, v in e["fields"])
        assert len(e["fields"]) <= 25 and len(e["title"]) <= 256
    evil = dict(D, name="GMGN claim http://free-sol.xyz now!!\n@everyone", symbol="[x](http://a.b)")
    title = build("post", PUMP, evil, SAFE, "ok", FACTS, T)[0]["title"].lower()
    assert "http" not in title and "gmgn" not in title and "@" not in title


if __name__ == "__main__": run(globals())
