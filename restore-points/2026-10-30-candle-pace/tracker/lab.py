"""The lab (spec §9): honest tests of the registered ideas in research/HYPOTHESES.md.

Learn on the first 60% of launch time, freeze every threshold and model, and only then score check A (next 20%) and
check B (last 20%). Reads a dataset file only (tracker/dataset.py); writes only under data/lab/. Rows count
`meta_weight` times (the stage-1 download design), and only CLUE_COLUMNS may be used as inputs.
"""
import argparse
import hashlib
import json
import platform
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import NamedTuple

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler
from scipy.stats import binom

from tracker import config
from tracker.config import DATA_DIR
from tracker.dataset import CLUE_COLUMNS, build_dataset
from tracker.money import paper_trade
from tracker.synth import make_rows, write

SPLIT = (0.6, 0.2, 0.2)
PERIODS = ("learn", "checkA", "checkB")
MIN_LEARN_DAYS = 7
COUNTED_LABELS = ("graded", "assumed_no")
DAY = 86400


def read_dataset(path):
    """The dataset as the lab reads it -- exact floats ("round_trip"): pandas' fast parser rounds ~40% of values in the
    last digit, so a frozen threshold could differ from the same value computed live and a tie could flip."""
    return pd.read_csv(path, low_memory=False, float_precision="round_trip")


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
BAR_RUNNERS = 3          # owner, 16 Oct: at least 3 different winning coins per check period (one or two lucky
                         # coins -- e.g. a sampled early fake that counts 10 times -- can't carry an idea)
LUCK_P = 0.05            # per check period: the runners must be unlikely (< 5%) to come from the base rate by luck
STATUS_ORDER = ("fail", "could be luck", "too few winning coins", "too few alerts")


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


def luck_p(alerts, base):
    """How likely at least this many (weighted) runners would turn up by luck at the base rate. Exact: under the base
    rate each alert runs independently, and a row of weight w adds w runners when it runs -- so one sampled coin of
    weight 10 is one chance, not ten (the weighted count is a sum of w x binomials). None when there is nothing to test."""
    w = alerts["meta_weight"].astype(float)
    if base is None or not len(alerts) or w.sum() == 0:
        return None
    p0 = min(max(float(base), 0.0), 1.0)
    wi = w.round().astype(int)
    obs = int(round(float((w * alerts["runner"]).sum())))
    pmf = np.array([1.0])
    for wv, n in wi[wi > 0].value_counts().items():
        spread = np.zeros(int(n) * int(wv) + 1)
        spread[::int(wv)] = binom.pmf(np.arange(int(n) + 1), int(n), p0)
        pmf = np.convolve(pmf, spread)
    return float(min(max(pmf[obs:].sum(), 0.0), 1.0))


def metrics(rows, mask):
    mask = mask.reindex(rows.index, fill_value=False) if len(rows) else mask
    a = rows[mask.astype(bool)] if len(rows) else rows
    w_all, w = rows["meta_weight"].sum(), a["meta_weight"]
    pnl = a["paper_pnl"] if "paper_pnl" in a else paper_pnl(a, rows["meta_sol_usd"].median() if len(rows) else None)
    contrib = list(w * pnl)
    alerts_w = float(w.sum())
    runners_w = float((w * a["runner"]).sum())
    base = base_rate(rows)
    return {"alerts_raw": int(len(a)), "alerts_w": alerts_w, "runners_w": runners_w,
            "runners_raw": int((a["runner"] == 1).sum()), "hit": runners_w / alerts_w if alerts_w else None,
            "base": base, "share": alerts_w / w_all if w_all else None,
            "pnl_usd": round(float(sum(contrib)), 2), "lottery": lottery(contrib), "luck_p": luck_p(a, base)}


def period_status(mm):
    """One check period against the bar: too few alerts to judge, a fail, too few different winning coins, luck, or pass."""
    if mm["alerts_raw"] < BAR_ALERTS:
        return "too few alerts"
    if mm["hit"] is None or mm["hit"] < BAR_HIT or mm["pnl_usd"] < 0:
        return "fail"
    if mm.get("runners_raw", 0) < BAR_RUNNERS:
        return "too few winning coins"
    if mm.get("luck_p") is None or mm["luck_p"] >= LUCK_P:
        return "could be luck"
    return "pass"


def passes(mA, mB):
    """The bar on BOTH check periods (spec §9 + the 16 Oct additions in HYPOTHESES): >= 30 alerts, >= 1 runner in 20
    (weighted), no paper loss, >= 3 different winning coins, and runners clearly above the base rate (not luck)."""
    return period_status(mA) == "pass" and period_status(mB) == "pass"


def verdict(mA, mB, threshold=0.0):
    if threshold is None:
        return "no data"
    found = {period_status(mA), period_status(mB)}
    if found == {"pass"}:
        return "pass"
    return next(s for s in STATUS_ORDER if s in found)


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
                                                           l2_regularization=1.0, early_stopping=False,
                                                           random_state=0)}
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


# ---------------------------------------------------------------- freeze, check, report
class NotEnoughData(Exception):
    pass


class FreezeMismatch(Exception):
    pass


ROOT = Path(__file__).resolve().parents[1]
CLUE_CODE = ("tracker/features.py", "tracker/context.py", "tracker/dataset.py")
CLUE_CONSTANTS = ("EARLY_FAKE_SAMPLE_PCT", "GRADE_GIVE_UP_H", "TRADE_AGES_MIN", "TRADE_GATE_M5_TXNS")  # config the clues use
RULES_CODE = ("tracker/lab.py", "tracker/money.py")          # the bar, the luck test, the money test
H13_HOLD = 0.2           # H13 cut-offs are set on the last 20% of the learn period, which the models never saw
MODEL_NAMES = ("lr", "gb")
PAST_ALERT_COLS = ["mint", "moment_min", "alert_ts", "score", "above_bar", "tracker_period", "model_version",
                   "weight"]


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _code_sha256(files):
    """Line endings don't count: git on Windows may check the same code out with CRLF or LF."""
    h = hashlib.sha256()
    for f in files:
        h.update((ROOT / f).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def clue_code_sha256():
    """The clue code files plus the config values they read (the busy gate, the download ages, the sample share, the
    grade give-up time): changing any of them changes the rows."""
    h = hashlib.sha256(_code_sha256(CLUE_CODE).encode())
    h.update(json.dumps({k: getattr(config, k) for k in CLUE_CONSTANTS}, sort_keys=True).encode())
    return h.hexdigest()


def library_versions():
    """Python and the libraries that read the dataset and run the models: a freeze is only valid with the same ones."""
    import scipy
    import sklearn
    return {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__,
            "scikit-learn": sklearn.__version__, "scipy": scipy.__version__, "joblib": joblib.__version__}


def rules_sha256():
    return _code_sha256(RULES_CODE)


def _git_commit():
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=10)
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT, capture_output=True,
                               text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    if head.returncode != 0:
        return "unknown"
    return head.stdout.strip() + ("-dirty" if dirty.stdout.strip() else "")


def _log(lab_dir, **event):
    with open(Path(lab_dir) / "lab_log.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"time": time.time(), **event}) + "\n")


def _clean(d):
    out = {}
    for k, v in d.items():
        if isinstance(v, (bool, np.bool_)):
            out[k] = bool(v)
        elif isinstance(v, (int, np.integer)):
            out[k] = int(v)
        elif isinstance(v, (float, np.floating)):
            out[k] = round(float(v), 6) if np.isfinite(v) else None
        else:
            out[k] = v
    return out


def _h13_tries():
    return [(f"H13{name}@T{m}/{_pct_label(p)}", Idea(f"H13{name}", f"score_{name}", "high", "trade"), m, p)
            for m in MOMENTS for name in MODEL_NAMES for p in CUTOFFS]


def _with_scores(rows, moment, models):
    out = rows[rows["moment"] == moment].copy()
    for name in MODEL_NAMES:
        model = models.get((moment, name))
        if model is not None and not isinstance(model, str):
            out[f"score_{name}"] = model_scores(model, out)
    return out


def learn(dataset_path, lab_dir, synthetic=False):
    """Fit every registered try on the learn period only and freeze it. Returns the freeze id."""
    dataset_path, lab_dir = Path(dataset_path), Path(lab_dir)
    c = counted(read_dataset(dataset_path))
    days = span_days(c)
    if not synthetic and days < MIN_LEARN_DAYS:
        raise NotEnoughData(f"only {days:.1f} days of usable coins so far; the lab needs at least {MIN_LEARN_DAYS} days "
                            f"before it learns anything (owner's rule: no real results before ~23 Oct)")
    k = cuts(c)
    rows = period(c, k["learn"]).copy()                 # the check periods are dropped here, before any label is read
    del c
    rows["paper_pnl"] = paper_pnl(rows)
    fid = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    fdir = lab_dir / fid
    fdir.mkdir(parents=True)
    hold_from = k["learn"][0] + (1 - H13_HOLD) * (k["learn"][1] - k["learn"][0])
    models, out, model_sha = {}, [], {}
    for moment in MOMENTS:
        at_m = rows[rows["moment"] == moment]
        for name, model in fit_models(at_m[at_m["created"] < hold_from]).items():
            models[(moment, name)] = model
            if not isinstance(model, str):
                f = fdir / f"model_T{moment}_{name}.joblib"
                joblib.dump(model, f)
                model_sha[f.name] = _sha256_file(f)
        scored = _with_scores(rows, moment, models)
        held_out = scored[scored["created"] >= hold_from]
        for tid, idea, m, pct in [t for t in tries() + _h13_tries() if t[2] == moment]:
            h13 = idea.id.startswith("H13")
            g = group(held_out if h13 else scored, idea.group)
            model = models.get((moment, idea.id[3:])) if h13 else None
            if isinstance(model, str):
                thr, note = None, model
            else:
                thr = fit_threshold(g, idea, pct) if idea.clue in g else None
                note = None if thr is not None else "no data"
            mm = metrics(g, alert_mask(g, idea, thr))
            out.append({"try": tid, "idea": idea._asdict(), "moment": moment, "cutoff": pct, "threshold": thr,
                        "note": note, "learn_rows": "held-out" if h13 else "all", "learn": _clean(mm)})
    freeze = {"split": list(SPLIT), "cuts": {p: list(v) for p, v in k.items()}, "counted_days": round(days, 3),
              "tries": out, "dataset_path": str(dataset_path.resolve()), "dataset_sha256": _sha256_file(dataset_path),
              "clue_code_sha256": clue_code_sha256(), "rules_sha256": rules_sha256(), "model_sha256": model_sha,
              "h13_held_out_from": hold_from, "git_commit": _git_commit(), "synthetic": bool(synthetic),
              "versions": library_versions(), "created": time.time()}
    (fdir / "freeze.json").write_text(json.dumps(freeze, indent=1), encoding="utf-8")
    _write_learn_report(fdir, fid, freeze)
    _log(lab_dir, event="learn", freeze=fid, synthetic=bool(synthetic), dataset_sha256=freeze["dataset_sha256"],
         freeze_sha256=_sha256_file(fdir / "freeze.json"))
    return fid


def _events(lab_dir):
    path = Path(lab_dir) / "lab_log.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _checked_before(lab_dir, fid):
    """Other freezes already checked. Re-checking the same freeze is not a new look: the freeze, the rules, the models
    and the data are all fingerprinted, so it can only give the same answer."""
    return len({e.get("freeze") for e in _events(lab_dir) if e.get("event") == "check"} - {fid})


def check(lab_dir, freeze_id):
    """Score check A and check B with everything frozen. Refuses if the freeze, the clue code or the dataset differ."""
    lab_dir = Path(lab_dir)
    fdir = lab_dir / freeze_id
    if not (fdir / "freeze.json").exists():
        raise FreezeMismatch(f"there is no freeze called {freeze_id!r}: run `learn` first")
    logged = [e for e in _events(lab_dir) if e.get("event") == "learn" and e.get("freeze") == freeze_id]
    if not logged or logged[-1].get("freeze_sha256") != _sha256_file(fdir / "freeze.json"):
        raise FreezeMismatch("the freeze file was changed after learn (or it isn't in lab_log.jsonl): a freeze "
                             "can't be edited; run `learn` again")
    fr = json.loads((fdir / "freeze.json").read_text(encoding="utf-8"))
    if fr["rules_sha256"] != rules_sha256():
        raise FreezeMismatch("the test rules (tracker/lab.py or tracker/money.py) changed since this freeze: run "
                             "`learn` again instead of checking an old freeze under new rules")
    if fr.get("versions", library_versions()) != library_versions():
        raise FreezeMismatch(f"Python or its libraries changed since this freeze ({fr['versions']} -> "
                             f"{library_versions()}): run `learn` again")
    for name, sha in fr["model_sha256"].items():
        if not (fdir / name).exists() or _sha256_file(fdir / name) != sha:
            raise FreezeMismatch(f"the frozen model file {name} changed or is missing: run `learn` again")
    if fr["clue_code_sha256"] != clue_code_sha256():
        raise FreezeMismatch("the clue code changed since this freeze: run `learn` again (a new freeze) instead of "
                             "checking an old freeze with new code")
    path = Path(fr["dataset_path"])
    if not path.exists() or _sha256_file(path) != fr["dataset_sha256"]:
        raise FreezeMismatch("the dataset file changed since this freeze: a check must score exactly the data the "
                             "freeze was made from; run `learn` again on the new file")
    c = counted(read_dataset(path))
    parts = {p: period(c, tuple(fr["cuts"][p])).copy() for p in PERIODS}
    fallback = c["meta_sol_usd"].median()
    for p in ("checkA", "checkB"):
        parts[p]["paper_pnl"] = paper_pnl(parts[p], fallback)
    models = {}
    for moment in MOMENTS:
        for name in MODEL_NAMES:
            f = fdir / f"model_T{moment}_{name}.joblib"
            models[(moment, name)] = joblib.load(f) if f.exists() else "not trainable"
    scored = {(p, m): _with_scores(parts[p], m, models) for p in PERIODS for m in MOMENTS}

    results = []
    for t in fr["tries"]:
        idea, m, thr = Idea(**t["idea"]), t["moment"], t["threshold"]
        a = group(scored[("checkA", m)], idea.group)
        results.append({**t, "idea_obj": idea, "checkA": _clean(metrics(a, alert_mask(a, idea, thr)))})
    by_id = {r["try"]: r for r in results}
    carried = set()
    for m in MOMENTS:
        for p in CUTOFFS:
            ids = {n: f"H13{n}@T{m}/{_pct_label(p)}" for n in MODEL_NAMES}
            ok = [n for n in MODEL_NAMES if by_id[ids[n]]["threshold"] is not None]
            if len(ok) == 2:
                carried.add(ids[pick_on_a(by_id[ids["lr"]]["checkA"], by_id[ids["gb"]]["checkA"])])
            elif ok:
                carried.add(ids[ok[0]])
    for r in results:
        if r["try"].startswith("H13") and r["try"] not in carried:
            r["checkB"] = None
            r["verdict"] = r["note"] or "not carried to check B (the other model did better on check A)"
            continue
        b = group(scored[("checkB", r["moment"])], r["idea_obj"].group)
        r["checkB"] = _clean(metrics(b, alert_mask(b, r["idea_obj"], r["threshold"])))
        r["verdict"] = verdict(r["checkA"], r["checkB"], threshold=r["threshold"])
        if r["verdict"] == "no data" and r["note"]:
            r["verdict"] = r["note"]
    warnings = [{"moment": m, "period": p, **_clean(metrics(scored[(p, m)], avoid_mask(scored[(p, m)])))}
                for m in MOMENTS for p in ("checkA", "checkB")]

    n_before = _checked_before(lab_dir, freeze_id)
    passed = [r["try"] for r in results if r["verdict"] == "pass"]
    pa_path = fdir / "past_alerts.csv"
    _write_past_alerts(pa_path, freeze_id, [r for r in results if r["verdict"] == "pass"], scored)
    if not fr["synthetic"]:                              # the practice trader reads data/lab/past_alerts.csv
        shutil.copyfile(pa_path, lab_dir / "past_alerts.csv")
    report = fdir / "report.md"
    _write_report(report, freeze_id, fr, results, warnings, n_before, passed)
    for r in results:
        r.pop("idea_obj")
    (fdir / "check_result.json").write_text(json.dumps({"results": results, "warnings": warnings}, indent=1),
                                            encoding="utf-8")
    _log(lab_dir, event="check", freeze=freeze_id, passed=passed)
    return {"freeze": freeze_id, "results": results, "passed": passed, "report": str(report),
            "past_alerts": str(pa_path), "checked_before": n_before}


def _oriented_score(rows, idea, thr):
    """Higher = stronger, for the practice trader: the clue itself, its negative for "low" ideas, 1/0 for yes/no."""
    if idea.kind == "low":
        return -rows[idea.clue]
    if idea.kind == "high":
        return rows[idea.clue]
    return alert_mask(rows, idea, thr).astype(float)


def _write_past_alerts(path, fid, passing, scored):
    frames = []
    for r in passing:
        idea, m, thr = r["idea_obj"], r["moment"], r["threshold"]
        for p in PERIODS:
            g = group(scored[(p, m)], idea.group)
            frames.append(pd.DataFrame({"mint": g["mint"], "moment_min": m, "alert_ts": (g["created"] + 60 * m).round(1),
                                        "score": _oriented_score(g, idea, thr),
                                        "above_bar": alert_mask(g, idea, thr).astype(int), "tracker_period": p,
                                        "model_version": f"{fid}:{r['try']}",
                                        "weight": g["meta_weight"].astype(int)}))
    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=PAST_ALERT_COLS)
    df[PAST_ALERT_COLS].to_csv(path, index=False)


def _day_text(ts):
    return time.strftime("%d %b %H:%M UTC", time.gmtime(ts))


def _cell(mm):
    """(alerts with their real share of coins, winning coins with the weighted count, hit vs base, paper $)."""
    if not mm:
        return "-", "-", "-", "-"
    hit = f"{mm['hit']:.1%}" if mm["hit"] is not None else "-"
    base = f"{mm['base']:.1%}" if mm["base"] is not None else "-"
    share = f" ({mm['share']:.1%} of coins)" if mm.get("share") is not None else ""
    return (f"{mm['alerts_raw']}{share}", f"{mm['runners_raw']} ({mm['runners_w']:g} weighted)", f"{hit} vs {base}",
            f"${mm['pnl_usd']:,.0f}")


def _write_learn_report(fdir, fid, fr):
    k = fr["cuts"]["learn"]
    lines = [f"# Learn report: freeze {fid}", "",
             "**MADE-UP COINS (a test of the tester) -- not real results.**" if fr["synthetic"] else "Real coins.", "",
             f"Learn period only: coins launched {_day_text(k[0])} to {_day_text(k[1])}. Check A and check B have not "
             "been looked at. H13 (the models) lines are measured on the last 20% of the learn period, which the "
             "models never trained on.", "",
             "| Try | Threshold | Alerts | Runners | Hit vs base | Paper $ |", "|---|---|---|---|---|---|"]
    for t in fr["tries"]:
        a, rn, hb, pnl = _cell(t["learn"])
        thr = t["note"] if t["threshold"] is None else f"{t['threshold']:g}"
        lines.append(f"| {t['try']} | {thr} | {a} | {rn} | {hb} | {pnl} |")
    (fdir / "learn_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_report(path, fid, fr, results, warnings, n_before, passed):
    k = fr["cuts"]
    lines = [f"# Lab report: freeze {fid}", "",
             "**MADE-UP COINS (a test of the tester) -- not real results.**" if fr["synthetic"] else "Real coins.", "",
             f"- Learned on coins launched {_day_text(k['learn'][0])} to {_day_text(k['learn'][1])}; check A "
             f"{_day_text(k['checkA'][0])} to {_day_text(k['checkA'][1])}; check B {_day_text(k['checkB'][0])} to "
             f"{_day_text(k['checkB'][1])}.",
             f"- Frozen {time.strftime('%d %b %Y %H:%M', time.localtime(fr['created']))} (code {fr['git_commit'][:12]}); "
             f"checked {time.strftime('%d %b %Y %H:%M')}.",
             f"- freezes checked before this one: {n_before} (every look is logged in lab_log.jsonl).",
             f"- Tries: {len(results)}. Passed the bar: {len(passed)}"
             + (f" -> {', '.join(passed)}." if passed else " -> none, so **no alerts**."),
             "- The bar, on BOTH checks: at least 30 alerts; at least 1 runner in 20 (weighted); the $50-per-alert "
             "paper test not losing money; 3+ winning coins (owner, 16 Oct); and runners clearly above the base "
             "rate (not luck, p < 0.05). \"too few alerts\" and \"too few winning coins\" mean not enough data "
             "yet (wait for more days), not that the idea failed. A lottery mark means the top 2 coins made more "
             "than half the paper profit. Alerts show their real share of coins; winning coins also show the "
             "weighted count.", ""]
    for m in MOMENTS:
        lines += [f"## Alert at {m} minutes after launch", "",
                  "| Try | A alerts | A runners | A hit vs base | A paper $ | B alerts | B runners | B hit vs base | "
                  "B paper $ | Lottery | Verdict |", "|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in (r for r in results if r["moment"] == m):
            a, b = _cell(r["checkA"]), _cell(r["checkB"])
            lot = "yes" if (r["checkA"] or {}).get("lottery") or (r["checkB"] or {}).get("lottery") else ""
            lines.append(f"| {r['try']} | {' | '.join(a)} | {' | '.join(b)} | {lot} | {r['verdict']} |")
        lines.append("")
    lines += ["## Warning idea H12c (serial launchers: 5+ earlier launches, none graduated; expected to run LESS)", "",
              "| Moment | Period | Coins marked | Runners | Hit vs base |", "|---|---|---|---|---|"]
    for w in warnings:
        a, rn, hb, _ = _cell(w)
        lines.append(f"| {w['moment']} min | {w['period']} | {a} | {rn} | {hb} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="The lab: learn -> freeze -> check (research/HYPOTHESES.md).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("learn", help="learn on the first 60%% of launch time and freeze").add_argument("--dataset")
    sub.add_parser("check", help="score check A and B for a freeze").add_argument("--freeze", required=True)
    sub.add_parser("demo", help="the whole run on made-up coins")
    a = ap.parse_args(argv)
    lab_dir = DATA_DIR.parent / "lab"
    lab_dir.mkdir(parents=True, exist_ok=True)
    if a.cmd == "learn":
        if a.dataset:
            path = Path(a.dataset)
        else:                                            # always a full build, never --from (review minor M5)
            path = lab_dir / f"dataset_all_{time.strftime('%Y-%m-%d_%H%M')}.csv.gz"
            build_dataset(DATA_DIR, path, 0, time.time())
        fid = learn(path, lab_dir)
        print(f"freeze: {fid}\nlearn report: {lab_dir / fid / 'learn_report.md'}\n"
              f"next: python -m tracker.lab check --freeze {fid}")
    elif a.cmd == "check":
        res = check(lab_dir, a.freeze)
        print(f"report: {res['report']}\npast alerts: {res['past_alerts']}")
        for t in res["passed"]:
            print(f"{t}: PASS")
    else:
        sdir = lab_dir / "synthetic"
        sdir.mkdir(parents=True, exist_ok=True)
        ds = sdir / "dataset.csv.gz"
        write(make_rows(seed=3, days=12, per_day=6000), ds)
        res = check(sdir, learn(ds, sdir, synthetic=True))
        print(f"MADE-UP COINS -- a test of the tester\nreport: {res['report']}")
        for t in res["passed"]:
            print(f"{t}: PASS")


if __name__ == "__main__":
    sys.exit(main())
