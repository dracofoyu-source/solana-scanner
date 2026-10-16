"""Clues about one coin as they were known at moment T (minutes after launch) -- the inputs to stage-2 predictions.

Pure: no I/O, no clock. Only trades and snapshots stamped at or before created + 60*T are used, and the context must
only hold facts from before the coin's launch (see tracker/context.py). Unknown inputs give None, never 0.
A trade is (ts, wallet_id, side "b"/"s", sol, tokens, price_sol, program "c"/"a", slot_key). The creator's own launch
buy is the coin's first trade, so "net SOL" already includes it.
"""
import math

LAB_MOMENTS = [2, 5, 10]
SOL_LEVELS = (5, 10, 20, 40)
SNIPER_S = 2
TRADE_KEYS = ("n_trades", "n_buys", "n_sells", "n_buyers", "n_sellers", "sol_in", "sol_out", "net_sol", "buy_share",
              "price_x", "net_sol_last1m", "net_sol_last3m", "trades_last1m", "trades_per_sol", "top1_share",
              "top5_share", "top10_share", "creator_sold", "creator_sold_share", "snipers_2s", "sniper_sol_share",
              "bot_trade_share", "proven_buyers") + tuple(f"secs_to_sol{s}" for s in SOL_LEVELS)
CTX_KEYS = ("creator_launches", "creator_graduated", "creator_runners", "same_name_1h", "same_name_6h")
SNAP_KEYS = ("mc_usd", "liq_usd", "m5_txns", "h1_vol", "chg_m5", "socials", "has_web", "boosted", "has_image")
COIN_KEYS = ("instant", "graduated_by_t", "creator_buy_sol")


def _f(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None


def _nonneg(x):
    x = _f(x)
    return x if x is not None and x >= 0 else None      # a negative market cap, liquidity or volume is a data error


def _get(d, *keys):
    """d[k1][k2]... or None as soon as a level is missing or isn't a dict (DexScreener sometimes sends odd shapes)."""
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def _share(part, whole):
    return part / whole if whole else None


def _trade_clues(coin, tr, ctx, t_end):
    out = dict.fromkeys(TRADE_KEYS)
    creator = coin.get("creator_wallet")
    buys = [x for x in tr if x[2] == "b"]
    sells = [x for x in tr if x[2] == "s"]
    sol = lambda x: _f(x[3]) or 0.0                     # noqa: E731
    out.update(n_trades=len(tr), n_buys=len(buys), n_sells=len(sells),
               n_buyers=len({x[1] for x in buys}), n_sellers=len({x[1] for x in sells}))
    sol_in, sol_out = sum(map(sol, buys)), sum(map(sol, sells))
    out.update(sol_in=sol_in, sol_out=sol_out, net_sol=sol_in - sol_out, buy_share=_share(len(buys), len(tr)))
    prices = [_f(x[5]) for x in tr if _f(x[5])]
    out["price_x"] = prices[-1] / prices[0] if prices else None
    for win, key in ((60, "1m"), (180, "3m")):
        recent = [x for x in tr if x[0] > t_end - win]
        out[f"net_sol_last{key}"] = sum(sol(x) if x[2] == "b" else -sol(x) for x in recent)
        if key == "1m":
            out["trades_last1m"] = len(recent)
    out["trades_per_sol"] = len(tr) / max(out["net_sol"], 0.1) if tr else None
    t0 = tr[0][0] if tr else None                       # launch second = the first trade (the creator's buy)
    cum = 0.0
    for x in tr:
        cum += sol(x) if x[2] == "b" else -sol(x)
        for lvl in SOL_LEVELS:
            if out[f"secs_to_sol{lvl}"] is None and cum >= lvl:
                out[f"secs_to_sol{lvl}"] = x[0] - t0
    held = {}
    for x in tr:
        held[x[1]] = held.get(x[1], 0.0) + (_f(x[4]) or 0.0) * (1 if x[2] == "b" else -1)
    pos = sorted((v for v in held.values() if v > 0), reverse=True)
    total = sum(pos)
    for n in (1, 5, 10):
        out[f"top{n}_share"] = _share(sum(pos[:n]), total)
    if creator is not None:
        bought = sum(_f(x[4]) or 0.0 for x in buys if x[1] == creator)
        sold = sum(_f(x[4]) or 0.0 for x in sells if x[1] == creator)
        out["creator_sold"] = int(sold > 0)
        out["creator_sold_share"] = _share(sold, bought)
    snipe = [x for x in buys if t0 is not None and x[0] < t0 + SNIPER_S and x[1] != creator]   # seconds t0, t0+1
    out["snipers_2s"] = len(snipe)
    out["sniper_sol_share"] = _share(sum(map(sol, snipe)), sol_in)
    bots = ctx.get("bot_wallets") or set()
    out["bot_trade_share"] = _share(sum(1 for x in tr if x[1] in bots), len(tr))
    out["proven_buyers"] = len({x[1] for x in buys} & (ctx.get("proven_wallets") or set()))
    return out


def _best_pair(pairs):
    best, key = None, None
    for p in pairs or []:
        if not isinstance(p, dict):
            continue
        k = (p.get("dex") != "pumpfun", _nonneg(_get(p, "vol", "h1")) or 0.0)
        if key is None or k > key:
            best, key = p, k
    return best


def _snap_clues(snaps, t_end):
    out = dict.fromkeys(SNAP_KEYS)
    seen = [s for s in snaps or [] if s.get("ts") is not None and s["ts"] <= t_end]
    if not seen:
        return out
    p = _best_pair(max(seen, key=lambda s: s["ts"]).get("pairs"))
    if p is None:
        return out
    buys, sells = _f(_get(p, "tx", "m5", "buys")), _f(_get(p, "tx", "m5", "sells"))
    out["mc_usd"] = _nonneg(p.get("mc")) or _nonneg(p.get("fdv"))
    out["liq_usd"] = _nonneg(p.get("liq"))
    out["m5_txns"] = buys + sells if buys is not None and sells is not None else None
    out["h1_vol"] = _nonneg(_get(p, "vol", "h1"))
    out["chg_m5"] = _f(_get(p, "chg", "m5"))
    out["socials"] = len(p["soc"]) if isinstance(p.get("soc"), list) else None
    out["has_web"] = int(p["web"] > 0) if isinstance(p.get("web"), int) else None
    out["boosted"] = int(bool(p.get("boost")))
    out["has_image"] = int(p["img"]) if isinstance(p.get("img"), bool) else None
    return out


def clues(coin, trades, snaps, ctx, t_min):
    t_end = coin["created"] + 60 * t_min
    mig = coin.get("migrated")
    out = {"t_min": t_min, "instant": int(bool(coin.get("instant"))),
           "graduated_by_t": int(mig is not None and mig <= t_end),
           "creator_buy_sol": _f(coin.get("sol_amount"))}
    out.update({k: ctx.get(k) for k in CTX_KEYS})
    if trades is None:
        out.update(dict.fromkeys(TRADE_KEYS))
        out["has_trades"] = 0
    else:
        tr = sorted((x for x in trades if x[0] <= t_end), key=lambda x: (x[0], x[7] or 0))
        out.update(_trade_clues(coin, tr, ctx, t_end))
        out["has_trades"] = int(bool(tr))
    out.update(_snap_clues(snaps, t_end))
    return out
