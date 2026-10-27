"""Gathers one coin's facts into a card: the Good/OK/Weak rating, risk flags, buy size, safety, launch bundles, Candle tracker
facts. Pure: the callers fetch the data (DexScreener pair, safety report, tracker facts) and pass it in."""
from discord_bot import guess, texts
from discord_bot.score import _f, _get, buy_impact, market_numbers, rating, risk_flags, score


def _guess(d):
    """The Guess line for a post, or None -- it can never stop the card (review 26 Oct)."""
    try:
        return guess.for_post(market_numbers(d)["mc"], _get(d, "chg", "h1"), d.get("px"))
    except Exception:                                   # noqa: BLE001
        return None


def build(kind, mint, d, safety, safety_status, facts, now, notes=(), tracker=None, bundle=None, bundle_status=None,
          tuned=None):
    """-> (embed, meta). meta is what result tracking needs: reference price + MC, score and band.
    bundle_status None: no launch-bundle check was made (no line on the card). tuned: the self-tuner's settings
    (tuner.load()); None: the rating's built-in cut points."""
    if d and not _f(d.get("liq")) and safety and _f(safety.get("liq_usd")):
        d = dict(d, liq=safety["liq_usd"])                  # DexScreener often lacks it for launch-style pools
    sc = score(d or {}, safety)
    if facts is None and tracker:                           # tracker database unreadable: what its web API knows
        facts = {"seen": bool(tracker.get("known")), "created": tracker.get("created"),
                 "graduated_at": tracker.get("graduated_at")} if tracker.get("known") else {"seen": False}
    created = (facts or {}).get("created") or (tracker or {}).get("created") or \
        ((_f((d or {}).get("pc")) or 0) / 1000 or None)
    age_min = (now - created) / 60 if created else None
    c = {"d": d, "n": market_numbers(d or {}), "safety": safety, "safety_status": safety_status, "score": sc,
         "flags": risk_flags(d, safety, facts, age_min, bundle) if d else [],
         "impact": buy_impact(d, 100, (safety or {}).get("pool_quote_usd")) if d else None,
         "facts": facts, "tracker": tracker, "age_min": age_min, "now": now, "notes": list(notes),
         "bundle": bundle, "bundle_status": bundle_status,
         "rating": rating(d, safety, age_min, good=(tuned or {}).get("good"), weak=(tuned or {}).get("weak"))
         if d else None,
         # Running-now posts only: the odds describe coins that passed the posting filters, not any scanned coin
         "guess": _guess(d) if kind == "post" and d else None}
    rt = c["rating"]                                        # /stats groups posts by this key ("good"/"ok"/"weak", 24 Oct on)
    meta = {"ref_px": _f((d or {}).get("px")), "ref_mc": c["n"]["mc"], "score": None,
            "band": rt["key"] if rt else "PARTIAL", "vol_mc": rt["vol_mc"] if rt else None}
    if c["guess"]:                                          # logged per post (kv guess:<message_id>) to score the line
        meta["guess"] = dict(c["guess"], h1=_get(d, "chg", "h1"))
    return texts.coin_card(kind, mint, c), meta
