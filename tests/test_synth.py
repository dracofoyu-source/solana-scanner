import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import pandas as pd
from tests._t import run
from tracker.dataset import COLUMNS
from tracker.features import TRADE_KEYS
from tracker.synth import make_rows


def wrate(rows):
    w = rows["meta_weight"]
    return (w * rows["runner"]).sum() / w.sum()


def trade_group(df):
    return df[(df["busy_by_t"] == 1) & (df["meta_weight"] > 0) & (df["meta_trades_ok"] == 1)
              & df["label_status"].isin(["graded", "assumed_no"]) & (df["meta_era"] == "v2")]


def test_shape_and_determinism():
    a, b, c = make_rows(seed=1, days=2, per_day=300), make_rows(seed=1, days=2, per_day=300), make_rows(seed=2, days=2, per_day=300)
    assert list(a.columns) == COLUMNS and len(a) == 2 * 300 * 3
    assert a.equals(b) and not a.equals(c)
    assert set(a["moment"]) == {2, 5, 10} and a["created"].is_monotonic_increasing


def test_trade_clues_only_in_trade_group():
    df = make_rows(seed=3, days=2, per_day=500)
    assert df.loc[df["busy_by_t"] == 0, list(TRADE_KEYS)].isna().all().all()
    assert df.loc[df["meta_trades_ok"] == 1, "n_trades"].notna().all()
    assert df.loc[df["meta_era"] == "v1", "n_trades"].isna().all() and (df.loc[df["meta_era"] == "v1", "meta_weight"] == 0).all()
    assert set(df["meta_weight"]) <= {0, 1, 10}


def test_planted_steady_signal():
    g = trade_group(make_rows(seed=4, days=10, per_day=4000))
    low = g[g["trades_per_sol"] <= g.groupby("moment")["trades_per_sol"].transform(lambda s: s.quantile(0.05))]
    assert wrate(low) >= 5 * wrate(g)


def test_planted_fading_signal():
    g = trade_group(make_rows(seed=5, days=10, per_day=4000))
    cut = g["created"].min() + 0.6 * (g["created"].max() - g["created"].min())
    for part, want in ((g[g["created"] < cut], "strong"), (g[g["created"] >= cut], "gone")):
        top = part[part["n_buyers"] >= part.groupby("moment")["n_buyers"].transform(lambda s: s.quantile(0.95))]
        lift = wrate(top) / wrate(part)
        assert lift >= 5 if want == "strong" else lift < 2, (want, lift)


def test_losers_mostly_lose():
    df = make_rows(seed=6, days=2, per_day=1500)
    losers = df[(df["label_status"] == "graded") & (df["runner"] == 0)]["meta_p24_x"]
    assert losers.median() < 0.5 and (losers < 1).mean() >= 0.8     # most memecoins are worth far less a day later


if __name__ == "__main__": run(globals())
