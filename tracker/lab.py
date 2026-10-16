"""The lab (spec §9): honest tests of the registered ideas in research/HYPOTHESES.md.

Learn on the first 60% of launch time, freeze every threshold and model, and only then score check A (next 20%) and
check B (last 20%). Reads a dataset file only (tracker/dataset.py); writes only under data/lab/. Rows count
`meta_weight` times (the stage-1 download design), and only CLUE_COLUMNS may be used as inputs.
"""
from typing import NamedTuple

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler

from tracker.dataset import CLUE_COLUMNS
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


# ---------------------------------------------------------------- H13: the combined models
def _model_rows(rows):
    """The only rows a model sees: busy by T with complete trades (whether trades are missing is never a signal)."""
    return rows[(rows["busy_by_t"] == 1) & (rows["meta_trades_ok"] == 1)]


def _signed_log(X):
    """sign(x) * log(1 + |x|): SOL amounts, counts and seconds are long-tailed; a straight line fits them on a log scale."""
    return np.sign(X) * np.log1p(np.abs(X))


def fit_models(learn_rows):
    """{"lr": logistic regression, "gb": gradient boosting}, trained on learn-period rows only, fixed settings (no
    tuning on the checks). A model that can't be trained is the string "not trainable: <reason>"."""
    rows = _model_rows(learn_rows)
    X, y, w = rows[list(CLUE_COLUMNS)].astype(float), rows["runner"].astype(int), rows["meta_weight"].astype(float)
    makers = {"lr": lambda: Pipeline([("log", FunctionTransformer(_signed_log)),
                                      ("impute", SimpleImputer(strategy="median", add_indicator=True)),
                                      ("scale", StandardScaler()), ("model", LogisticRegression(max_iter=2000))]),
              "gb": lambda: HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15,
                                                           l2_regularization=1.0, random_state=0)}
    out = {}
    for name, make in makers.items():
        if len(rows) == 0 or y.nunique() < 2:
            out[name] = f"not trainable: {'no rows' if len(rows) == 0 else 'only one outcome in the learn period'}"
            continue
        model = make()
        try:
            if name == "lr":
                model.fit(X, y, model__sample_weight=w)
            else:
                model.fit(X, y, sample_weight=w)
        except ValueError as e:
            out[name] = f"not trainable: {e}"
            continue
        out[name] = model
    return out


def model_scores(model, rows):
    """Runner probability for rows a model may score; NaN elsewhere (those rows are never alerted by H13)."""
    out = pd.Series(float("nan"), index=rows.index)
    ok = _model_rows(rows)
    if isinstance(model, str) or not len(ok):
        return out
    out.loc[ok.index] = model.predict_proba(ok[list(CLUE_COLUMNS)].astype(float))[:, 1]
    return out


def pick_on_a(mA_lr, mA_gb):
    """The model carried to check B: the higher hit rate on check A, then the higher paper profit, then "lr"."""
    key = lambda mm: (mm["hit"] if mm["hit"] is not None else -1.0, mm["pnl_usd"])   # noqa: E731
    return "gb" if key(mA_gb) > key(mA_lr) else "lr"
