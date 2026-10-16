"""Gathers one coin's facts into a card: score, reasons, risk flags, buy size, safety, Candle tracker facts. Pure: the
callers fetch the data (DexScreener pair, safety report, tracker facts) and pass it in."""
from discord_bot import texts
from discord_bot.score import _f, buy_impact, market_numbers, risk_flags, score


def build(kind, mint, d, safety, safety_status, facts, now, notes=(), tracker=None):
    """-> (embed, meta). meta is what result tracking needs: reference price + MC, score and band."""
    sc = score(d or {}, safety)
    created = (facts or {}).get("created") or (tracker or {}).get("created") or \
        ((_f((d or {}).get("pc")) or 0) / 1000 or None)
    age_min = (now - created) / 60 if created else None
    c = {"d": d, "n": market_numbers(d or {}), "safety": safety, "safety_status": safety_status, "score": sc,
         "flags": risk_flags(d, safety, facts, age_min) if d else [], "impact": buy_impact(d) if d else None,
         "facts": facts, "tracker": tracker, "age_min": age_min, "now": now, "notes": list(notes)}
    meta = {"ref_px": _f((d or {}).get("px")), "ref_mc": c["n"]["mc"], "score": sc["total"], "band": sc["label"]}
    return texts.coin_card(kind, mint, c), meta
