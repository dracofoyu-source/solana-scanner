"""The lab (spec §9): honest tests of the registered ideas in research/HYPOTHESES.md.

Learn on the first 60% of launch time, freeze every threshold and model, and only then score check A (next 20%) and
check B (last 20%). Reads a dataset file only (tracker/dataset.py); writes only under data/lab/. Rows count
`meta_weight` times (the stage-1 download design), and only CLUE_COLUMNS may be used as inputs.
"""
from typing import NamedTuple

import pandas as pd

from tracker.money import paper_trade

SPLIT = (0.6, 0.2, 0.2)
PERIODS = ("learn", "checkA", "checkB")
MIN_LEARN_DAYS = 7
COUNTED_LABELS = ("graded", "assumed_no")
DAY = 86400


def counted(df):
    """The rows the tests may use: era v2, a known outcome, and a design weight above 0."""
    keep = (df["meta_era"] == "v2") & df["label_status"].isin(COUNTED_LABELS) & (df["meta_weight"] > 0)
    return df[keep]


def span_days(df):
    return (df["created"].max() - df["created"].min()) / DAY if len(df) else 0.0


def cuts(df, split=SPLIT):
    """{period: (start, end)} in launch time, end-exclusive; learn = first 60% of the span, then 20% and 20%."""
    t0, end = float(df["created"].min()), float(df["created"].max()) + 1
    span = end - t0
    t1 = t0 + split[0] * span
    t2 = t1 + split[1] * span
    return {"learn": (t0, t1), "checkA": (t1, t2), "checkB": (t2, end)}


def period(df, cut):
    return df[(df["created"] >= cut[0]) & (df["created"] < cut[1])]


def group(df, name):
    """"trade": coins busy by T (the only ones with trade clues); "all": every counted row."""
    if name == "trade":
        return df[df["busy_by_t"] == 1]
    if name == "all":
        return df
    raise ValueError(f"unknown group {name!r}")


def base_rate(df):
    w = df["meta_weight"].sum()
    return float((df["meta_weight"] * df["runner"]).sum() / w) if w else None


# ---------------------------------------------------------------- the registered ideas (research/HYPOTHESES.md)
class Idea(NamedTuple):
    id: str
    clue: str
    kind: str          # "low" / "high": rank; "eq0" / "eq1": clue == 0 / 1; "ge1": clue >= 1; "avoid": reported only
    group: str         # "trade" (busy by T, trade clues) or "all"


IDEAS = [Idea("H1", "trades_per_sol", "low", "trade"),
         Idea("H2a", "secs_to_sol10", "low", "trade"), Idea("H2b", "secs_to_sol20", "low", "trade"),
         Idea("H3", "n_buyers", "high", "trade"),
         Idea("H4a", "net_sol_last1m", "high", "trade"), Idea("H4b", "net_sol_last3m", "high", "trade"),
         Idea("H5", "top10_share", "low", "trade"),
         Idea("H6", "creator_sold", "eq0", "trade"),
         Idea("H7a", "snipers_2s", "low", "trade"), Idea("H7b", "sniper_sol_share", "low", "trade"),
         Idea("H8", "bot_trade_share", "low", "trade"),
         Idea("H9", "proven_buyers", "ge1", "trade"),
         Idea("H10a", "same_name_1h", "eq0", "all"), Idea("H10b", "same_name_6h", "eq0", "all"),
         Idea("H11a", "socials", "ge1", "all"), Idea("H11b", "has_web", "eq1", "all"),
         Idea("H11c", "has_image", "eq1", "all"),
         Idea("H12a", "creator_graduated", "ge1", "all"), Idea("H12b", "creator_runners", "ge1", "all"),
         Idea("H12c", "creator_launches", "avoid", "all")]          # serial launchers: >= 5 launches, none graduated
CUTOFFS = (0.01, 0.001, 0.05)
MOMENTS = (2, 5, 10)
FIXED = {"eq0": 0.0, "eq1": 1.0, "ge1": 1.0}
BAR_ALERTS, BAR_HIT, LOTTERY_SHARE = 30, 1 / 20, 0.5


def _pct_label(pct):
    return f"{pct * 100:g}%"


def tries():
    """Every (try id, idea, moment, cutoff) that is tested -- the full, registered list (H13 models are added apart)."""
    out = []
    for moment in MOMENTS:
        for idea in IDEAS:
            if idea.kind in ("low", "high"):
                out += [(f"{idea.id}@T{moment}/{_pct_label(p)}", idea, moment, p) for p in CUTOFFS]
            elif idea.kind != "avoid":
                out.append((f"{idea.id}@T{moment}", idea, moment, None))
    return out


def fit_threshold(rows, idea, pct):
    """Rank ideas: the clue value where the weighted share at or beyond it first reaches pct (ties all count);
    yes/no ideas: their fixed value. None when the clue is missing for every row ("no data")."""
    ok = rows[rows[idea.clue].notna()]
    if not len(ok) or idea.kind == "avoid":
        return None
    if idea.kind in FIXED:
        return FIXED[idea.kind]
    w = ok.groupby(idea.clue)["meta_weight"].sum().sort_index(ascending=idea.kind == "low")
    share = w.cumsum() / w.sum()
    return float(share.index[(share >= pct).argmax()])


def alert_mask(rows, idea, thr):
    v = rows[idea.clue] if idea.clue in rows else pd.Series(float("nan"), index=rows.index)
    if thr is None or idea.kind == "avoid":
        return pd.Series(False, index=rows.index)
    if idea.kind == "low":
        return v <= thr
    if idea.kind == "high":
        return v >= thr
    if idea.kind == "ge1":
        return v >= thr
    return v == thr                                           # eq0 / eq1 (NaN never equals)


def avoid_mask(rows):
    """H12c: serial launchers (5+ earlier launches, none graduated) -- expected to run LESS; reported, never alerted."""
    return (rows["creator_launches"] >= 5) & (rows["creator_graduated"] == 0)


def paper_pnl(rows, fallback_sol_usd=None):
    """Each row's paper result in $ ($50 buy); the lab adds it once as a column so metrics don't redo it."""
    fb = fallback_sol_usd or (rows["meta_sol_usd"].median() if len(rows) else None)
    return pd.Series([paper_trade(r, fallback_sol_usd=fb)["pnl_usd"] for _, r in rows.iterrows()], index=rows.index,
                     dtype=float)


def lottery(contributions):
    total = float(sum(contributions))
    if total <= 0:
        return False
    top = sorted(contributions, reverse=True)[:2]
    return sum(top) > LOTTERY_SHARE * total


def metrics(rows, mask):
    mask = mask.reindex(rows.index, fill_value=False) if len(rows) else mask
    a = rows[mask.astype(bool)] if len(rows) else rows
    w_all, w = rows["meta_weight"].sum(), a["meta_weight"]
    pnl = a["paper_pnl"] if "paper_pnl" in a else paper_pnl(a, rows["meta_sol_usd"].median() if len(rows) else None)
    contrib = list(w * pnl)
    alerts_w = float(w.sum())
    runners_w = float((w * a["runner"]).sum())
    return {"alerts_raw": int(len(a)), "alerts_w": alerts_w, "runners_w": runners_w,
            "runners_raw": int((a["runner"] == 1).sum()), "hit": runners_w / alerts_w if alerts_w else None,
            "base": base_rate(rows), "share": alerts_w / w_all if w_all else None,
            "pnl_usd": round(float(sum(contrib)), 2), "lottery": lottery(contrib)}


def _broken(mm):
    out = set()
    if mm["alerts_raw"] < BAR_ALERTS:
        out.add("count")
    if mm["hit"] is not None and mm["hit"] < BAR_HIT:
        out.add("hit")
    if mm["pnl_usd"] < 0:
        out.add("money")
    return out


def passes(mA, mB):
    """The bar (spec §9) on BOTH check periods: >= 30 alerts, >= 1 runner in 20 (weighted), no paper loss."""
    return all(not _broken(mm) and mm["hit"] is not None for mm in (mA, mB))


def verdict(mA, mB, threshold=0.0):
    if threshold is None:
        return "no data"
    if passes(mA, mB):
        return "pass"
    broken = _broken(mA) | _broken(mB)
    return "too few alerts" if broken == {"count"} else "fail"
