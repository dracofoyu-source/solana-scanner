"""The lab (spec §9): honest tests of the registered ideas in research/HYPOTHESES.md.

Learn on the first 60% of launch time, freeze every threshold and model, and only then score check A (next 20%) and
check B (last 20%). Reads a dataset file only (tracker/dataset.py); writes only under data/lab/. Rows count
`meta_weight` times (the stage-1 download design), and only CLUE_COLUMNS may be used as inputs.
"""
import pandas as pd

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
