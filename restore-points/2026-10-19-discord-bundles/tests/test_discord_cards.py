"""The richer coin card (discord_bot/cards.py + texts.coin_card): labels, honesty lines, no brands or links, Discord's
size limits, partial scores, posts vs scans."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from tests._t import run
from discord_bot import texts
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


def test_post_card_like_the_example():
    e, meta = build("post", PUMP, D, SAFE, "ok", FACTS, T)
    f = dict(e["fields"])
    assert e["title"] == "Running now: Playground ($PLAY) | \U0001f7e2 STRONG 95/100"
    assert e["description"] == texts.DESC_SCORE and "not a forecast" in e["description"]
    assert e["footer"] == texts.LABEL_RUNNING and "No auto-trading" in e["footer"] and e["color"] == 0x2ECC71
    assert f["Contract address"] == f"```\n{PUMP}\n```"                       # easy to select and copy
    assert "MC $47.2K" in f["Market"] and "37.7% of MC" in f["Market"] and "Age" in f["Market"]
    assert "282 buys / 189 sells (60% buys)" in f["Buying pressure"] and "not proof" in f["Buying pressure"]
    assert "Mint authority off" in f["Safety check"] and "3.2% / 21.0%" in f["Safety check"]
    assert "Holders: 1,030" in f["Safety check"] and "can't" in f["Safety check"]
    assert "creator launched 9 coins in 24 h" in f["Candle tracker"] and "3 other coins" in f["Candle tracker"]
    assert f["Score breakdown"] == "Momentum 35/40 | Market 25/25 | Safety 35/35"
    assert "A $100 buy moves the market cap about" in f["Buy size"] and "MC change: 5m" in f["Buying pressure"]
    assert "Reference MC $47.2K" in f["Result tracking"] and "losses included" in f["Result tracking"]
    for kind in ("post", "scan"):                                              # owner: no prices anywhere, MC only
        body = text_of(build(kind, PUMP, D, SAFE, "ok", FACTS, T)[0])
        assert "price" not in body.lower() and "$0.0000" not in body, body
    assert "Creator launched 9 coins in 24 h" in f["Risk flags"]
    assert meta == {"ref_px": 0.00004724, "ref_mc": 47200.0, "score": 95, "band": "STRONG"}


def test_partial_and_missing_parts():
    e, meta = build("post", PUMP, D, None, "busy", None, T)
    f = dict(e["fields"])
    assert e["title"].endswith("⚪ ?/100 (partial: no safety data)") and meta["band"] == "PARTIAL"
    na, _ = build("post", PUMP, D, dict(SAFE, mint_off=None), "ok", FACTS, T)
    assert "Mint authority n/a" in dict(na["fields"])["Safety check"]
    assert meta["score"] is None and "Safety n/a" in f["Score breakdown"]
    assert "unavailable right now" in f["Safety check"] and "unavailable" in f["Candle tracker"]
    clean, _ = build("post", PUMP, D, dict(SAFE, top10=10), "ok", dict(FACTS, creator_launches_24h=1, same_name_1h=0), T)
    assert dict(clean["fields"])["Risk flags"] == texts.NO_FLAGS


def test_real_world_gaps_filled():
    no_liq = dict(D, liq=None)                                                # DexScreener often has no liquidity here
    e, _ = build("post", PUMP, no_liq, dict(SAFE, liq_usd=17800, pool_quote_usd=10000), "ok", FACTS, T)
    f = dict(e["fields"])
    assert "Liq $17.8K (37.7% of MC)" in f["Market"] and "about 2.0%" in f["Buy size"]   # from the safety report
    one = build("post", PUMP, D, dict(SAFE, linked=1), "ok", dict(FACTS, creator_launches_24h=1, same_name_1h=1), T)[0]
    g = dict(one["fields"])
    assert "creator launched 1 coin in 24 h" in g["Candle tracker"] and "1 other coin used" in g["Candle tracker"]
    assert "1 linked-wallet flag" in g["Risk flags"] and "1 linked-wallet flags" not in g["Risk flags"]
    why = g["Why it's here"].split("\n")
    assert "Buy share" in why[0] or "Volume" in why[0] or "Active" in why[0]   # momentum first, like the example


def test_scan_card():
    e, meta = build("scan", PUMP, D, SAFE, "ok", {"seen": False}, T, notes=["graduated"],
                    tracker={"known": True, "peak_m5": 120, "last_h1": 300})
    f = dict(e["fields"])
    assert e["title"].startswith("Playground ($PLAY) | ") and e["footer"] == texts.LABEL_SCAN
    assert "Result tracking" not in f and f["Notes"] == "graduated" and "What stands out" in f
    assert "not seen" in f["Candle tracker"].lower() and "links not shown" in f["Socials"]
    bare, _ = build("scan", PUMP, D, None, "error", None, T, tracker={"known": True, "mint": PUMP})   # no launch time
    assert dict(bare["fields"])["Candle tracker"].startswith("Saw it launch")
    nothing, _ = build("scan", PUMP, None, None, "missing", None, T, notes=[texts.NOT_FOUND])
    assert dict(nothing["fields"]).get("Notes") == texts.NOT_FOUND and "Market" not in dict(nothing["fields"])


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
