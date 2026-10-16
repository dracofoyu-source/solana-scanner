"""Made-up coins for testing the tester: rows in exactly the dataset's COLUMNS format, with patterns planted on purpose.

Nothing here is real data. The rows copy the real dataset's structure -- eras, the trade group (busy by T), the design
weights (10 for the 1-in-10 sample of early fakes, 0 for the rest), labels, money columns -- so the lab can be checked
against a known answer: a planted clue that keeps working must pass, one that only worked early must fail.
"""
import numpy as np
import pandas as pd

from tracker.dataset import CLUE_COLUMNS, COLUMNS, TRADE_V2_FROM
from tracker.features import TRADE_KEYS

# name: (clue, direction, runner-chance factor, "all" periods or only "learn" (first 60% of launch time), top share)
PLANTS = {"steady": ("trades_per_sol", "low", 20.0, "all", 0.05),
          "fading": ("n_buyers", "high", 20.0, "learn", 0.05)}
BASE_CHANCE, TRADE_GROUP_LIFT = 1 / 350, 5.0
MOMENTS = (2, 5, 10)


def _clue(rng, key, n):
    """A plausible-looking value per clue; the lab only needs numbers with spread, not realism."""
    if key.startswith(("n_", "trades_last", "snipers", "proven", "creator_launches", "creator_graduated",
                       "creator_runners", "same_name", "socials", "m5_txns")):
        lam = {"n_trades": 60, "n_buys": 40, "n_sells": 20, "n_buyers": 25, "n_sellers": 12, "trades_last1m": 8,
               "snipers_2s": 1, "proven_buyers": 0.1, "creator_launches": 1.5, "creator_graduated": 0.05,
               "creator_runners": 0.02, "same_name_1h": 0.5, "same_name_6h": 2, "socials": 0.6, "m5_txns": 20}
        return rng.poisson(lam.get(key, 3), n).astype(float)
    if key.endswith("share"):
        return rng.beta(2, 5, n)
    if key.startswith(("creator_sold", "has_", "boosted", "instant", "graduated_by_t")):
        p = {"creator_sold": 0.3, "has_web": 0.3, "has_image": 0.9, "boosted": 0.01, "instant": 0.0,
             "graduated_by_t": 0.02}
        return (rng.random(n) < p.get(key, 0.5)).astype(float)
    if key in ("chg_m5", "net_sol_last1m", "net_sol_last3m"):
        return rng.normal(0, 5, n)
    return rng.lognormal(1.5, 1.0, n)                 # SOL amounts, seconds, prices, market caps, volumes


def make_rows(seed=0, days=10, per_day=1500, start=TRADE_V2_FROM, plants=PLANTS):
    rng = np.random.default_rng(seed)
    n = days * per_day
    created = np.sort(start + rng.random(n) * days * 86400)
    era = np.where(rng.random(n) < 0.05, "v1", "v2")
    busy = rng.random(n) < 0.20
    fake = busy & (rng.random(n) < 0.60)                 # early fakes: busy at first, quiet by 10 min
    sampled = fake & (rng.random(n) < 0.10)
    weight = np.where(sampled, 10, np.where(fake, 0, 1))
    weight = np.where(era == "v1", 0, weight)
    capped = busy & (rng.random(n) < 0.02)
    why = np.where(sampled, "sample", np.where(busy & ~fake, "busy", None))

    coin = {"mint": np.array([f"SYN{i:041d}" for i in range(n)]), "created": created, "era": era, "busy": busy,
            "weight": weight, "capped": capped, "why": why}
    rows = pd.DataFrame({k: np.repeat(v, len(MOMENTS)) for k, v in coin.items()})
    rows["moment"] = np.tile(MOMENTS, n)
    m = len(rows)
    for key in CLUE_COLUMNS:
        rows[key] = _clue(rng, key, m)
    rows["busy_by_t"] = rows["busy"].astype(int)
    rows.loc[rows["busy"], "m5_txns"] += 30
    has_trades = rows["busy"] & ~rows["capped"] & (rows["era"] == "v2")
    rows.loc[~has_trades, list(TRADE_KEYS)] = np.nan
    rows["meta_trades_ok"] = np.where(rows["busy"] & (rows["era"] == "v2"), (~rows["capped"]).astype(float), np.nan)

    chance = np.full(m, BASE_CHANCE) * np.where(rows["busy"], TRADE_GROUP_LIFT, 1.0)
    learn_end = created.min() + 0.6 * (created.max() - created.min())
    for clue, direction, factor, period, top in plants.values():
        vals = rows[clue].where(has_trades)
        q = vals.groupby(rows["moment"]).transform(lambda s: s.quantile(top if direction == "low" else 1 - top))
        hit = (vals <= q) if direction == "low" else (vals >= q)
        if period == "learn":
            hit &= rows["created"] < learn_end
        chance = np.where(hit, chance * factor, chance)
    runner = (rng.random(m) < np.minimum(chance, 0.95)).astype(int)

    graded = pd.Series(runner, index=rows.index).groupby(rows["mint"]).transform("max").astype(bool) | rows["busy"]
    status = np.where(graded, "graded", "assumed_no")
    other = rng.random(n)
    override = np.select([other < 0.03, other < 0.05, other < 0.06, other < 0.08],
                         ["pending", "unlabeled", "not_new", "instant"], default="")
    override = np.repeat(override, len(MOMENTS))
    status = np.where(override != "", override, status)
    rows["instant"] = (status == "instant").astype(float)
    known = np.isin(status, ["graded", "instant"])

    rows["label_status"] = status
    rows["runner"] = np.where(np.isin(status, ["graded", "instant"]), runner,
                              np.where(status == "assumed_no", 0, np.nan))
    rows["peak_x"] = np.where(known, np.where(runner == 1, 10 + rng.exponential(20, m), rng.uniform(1, 9.9, m)), np.nan)
    rows["mins_to_10x"] = np.where(known & (runner == 1), rng.uniform(1, 1400, m), np.nan)
    rows["coarse"] = np.where(known, 0, np.nan)
    rows["meta_entry_sol"] = np.where(known, np.exp(rng.uniform(np.log(3e-8), np.log(3e-7), m)), np.nan)
    # a day later most memecoins are worth far less: losers end at 0-0.1x (60%), 0.1-1x (30%) or 1-3x (10%)
    loser = np.select([rng.random(m) < 0.6, rng.random(m) < 0.75],
                      [rng.uniform(0, 0.1, m), rng.uniform(0.1, 1, m)], default=rng.uniform(1, 3, m))
    rows["meta_p24_x"] = np.where(known, np.where(runner == 1, rng.uniform(0.5, 30, m), loser), np.nan)
    grad = (runner == 1) & (rng.random(m) < 0.7) | (rows["busy"] & (rng.random(m) < 0.05))
    rows["meta_migrated_s"] = np.where(grad, rng.uniform(60, 3600, m), np.nan)
    rows["meta_sol_usd"] = 150.0
    rows["meta_era"], rows["meta_weight"], rows["meta_why"] = rows["era"], rows["weight"], rows["why"]
    return rows[COLUMNS].reset_index(drop=True)


def write(df, path):
    df.to_csv(path, index=False, compression="gzip")
