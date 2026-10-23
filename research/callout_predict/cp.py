"""Callout top prediction, Part 1 backtest: the rules in PREREG.md as code (section numbers in the comments).
Pure functions plus run(), which reads the pinned pull file, makes the one held-back test and writes RESULT.md,
results.json and test_predictions.csv next to this file. Practice only: nothing here posts, trades or touches the server.

Run from the repo root:  python research/callout_predict/cp.py"""
import bisect
import csv
import gzip
import hashlib
import json
import math
import pathlib
import statistics
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from tracker.config import RUNNER_WICK_MAX                                    # noqa: E402
from tracker.grader import _next_candle, _top, nonstandard_curve              # noqa: E402

PULL = HERE / "_data" / "pull-20261023-105954.tsv.gz"
PULL_SHA256 = "e467cd4e7cea71b28e84c484dd989e853bffac2946f000a48ec50c2d9a80ec26"
PULLED_AT = datetime(2026, 10, 23, 10, 59, 54, tzinfo=timezone.utc).timestamp()
V4_FROM = datetime(2026, 10, 21, 1, 8, 3, tzinfo=timezone.utc).timestamp()   # 20 Oct 21:08:03 EDT: 1-10 rating

MIN_MC = 25_000
DAY = 86400
COVER_S = 23 * 3600
SNAP_MAX_AGE_S = 1800
UP, DOWN = 1.5, 0.5
MC_BANDS = (40_000, 75_000)
AGE_BANDS = (5, 15)
SHRINK = 20
C_LOGIT = 0.5
MIN_POS = 5
N_BOOT = 2000
SEED = 20261023
CAL_GROUPS, CAL_MIN, CAL_TOL, CAL_MIN_JUDGED = 5, 30, 0.10, 3
SEP_RATIO = 1.5
RANGE_OK = (0.40, 0.60)
RANGE_MIN_CELL = 30
LABELS = ("y2", "y5", "y10", "ydump")
SNAP_INPUTS = ("x_h1", "x_m5", "x_vol", "x_liq", "x_buy", "x_tx", "x_soc", "x_web")
INPUTS = ("x_mc", "x_age", "x_grad") + SNAP_INPUTS


def num(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


# ---------------------------------------------------------------- data (section 1)

def load(path=PULL):
    posts, coins, c1, c5, snaps = [], {}, {}, {}, defaultdict(list)
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            tag, _, rest = line.partition("\t")
            if tag == "T":
                posts.append(json.loads(rest))
            elif tag == "M":
                o = json.loads(rest)
                coins[o["mint"]] = o
            elif tag == "C":
                o = json.loads(rest)
                slot = c1 if o.get("interval") == "1m" else c5 if o.get("interval") == "5m" else None
                if slot is not None and (o["mint"] not in slot or o["fetched"] >= slot[o["mint"]][0]):
                    slot[o["mint"]] = (o["fetched"], [tuple(x[:5]) for x in o["candles"]])   # the newest fetch
            elif tag == "S":
                o = json.loads(rest)
                pairs = [x for x in o.get("pairs") or [] if isinstance(x, dict)]
                if pairs:                                   # lines with no pair are skipped, as in build.py
                    snaps[o["mint"]].append((o["ts"], pairs))
    for m in snaps:
        snaps[m].sort(key=lambda s: s[0])
    return {"posts": posts, "coins": coins, "c1": c1, "c5": c5, "snaps": snaps}


# ---------------------------------------------------------------- which posts count (section 2)

def first_posts(posts):
    """Rules 1-2: posts at $25K+, a coin's repeat within 24 h of its last counted post dropped."""
    kept, last, why = [], {}, defaultdict(int)
    for p in sorted(posts, key=lambda r: r["posted"]):
        if (num(p.get("ref_mc")) or 0) < MIN_MC:
            why["under $25K"] += 1
            continue
        m = p["mint"]
        if m in last and p["posted"] < last[m] + DAY:
            why["repeat within 24 h"] += 1
            continue
        last[m] = p["posted"]
        kept.append(p)
    return kept, dict(why)


def reference(c1, c5, t):
    """Rule 4: (price, end of that candle) = the close of the last candle that ended at or before the post, from the
    1-minute list, else the 5-minute list; a list counts only if it was fetched at or after the post."""
    for lst, iv in ((c1, 60), (c5, 300)):
        if lst and lst[0] >= t:
            full = [c for c in lst[1] if c[0] + iv <= t]
            if full and full[-1][4] > 0:
                return full[-1][4], full[-1][0] + iv
    return None


def covered(c1, c5, t):
    """Rule 5: the newest fetch is at least 23 h after the post."""
    return max([x[0] for x in (c1, c5) if x] or [0]) >= t + COVER_S


# ---------------------------------------------------------------- labels (section 3)

def window(c1, c5, t, ref_end):
    """The candles after the post, the runner grader's way (tracker.grader.grade), as (ts, o, h, l, c, seconds)."""
    one = c1[1] if c1 else []
    five = c5[1] if c5 else []
    end = t + DAY
    c1m_end = one[-1][0] + 60 if one else ref_end
    return sorted([(*c[:5], 60) for c in one if ref_end <= c[0] < end] +
                  [(*c[:5], 300) for c in five if ref_end <= c[0] < end and c[0] + 300 > c1m_end])


def bottom(c):
    """The mirror of tracker.grader._top: a candle's low counted at least 1/RUNNER_WICK_MAX of its open/close."""
    return max(c[3], min(c[1], c[4]) / RUNNER_WICK_MAX)


def outcome(later, ref):
    peak, peak_pairs, first, lows = ref, 0, None, []
    for i, a in enumerate(later):
        b = _next_candle(later, i)
        if b is None:
            continue
        hi, lo = min(_top(a), _top(b)), max(bottom(a), bottom(b))
        lows.append(lo)
        if hi > peak:
            peak, peak_pairs = hi, len(lows)
        if first is None:
            up, dn = hi >= UP * ref, lo <= DOWN * ref
            if up or dn:
                first = "both" if up and dn else "up" if up else "down"
    dips = lows[:peak_pairs] if peak_pairs else lows
    return {"top_x": peak / ref, "dump": int(first == "down"), "first": first or "neither",
            "dip_x": min([1.0] + [x / ref for x in dips]),
            "single_x": max([1.0] + [c[2] / ref for c in later])}          # information B: one highest candle


def is_nonstandard(coin, c1, c5):
    return nonstandard_curve(coin["created"], coin.get("migrated"), c1[1] if c1 else [], c5[1] if c5 else [])


def labels(o, nonstd):
    top = min(o["top_x"], 1.0) if nonstd else o["top_x"]
    return {"top_x": top, "y2": int(top >= 2), "y5": int(top >= 5), "y10": int(top >= 10), "ydump": o["dump"]}


# ---------------------------------------------------------------- inputs (section 4)

def snapshot(snaps_of_mint, t):
    """The newest snapshot at or before the post, at most 30 min old; its best pair (pool first, then h1 volume)."""
    i = bisect.bisect_right([s[0] for s in snaps_of_mint], t) - 1
    if i < 0 or t - snaps_of_mint[i][0] > SNAP_MAX_AGE_S:
        return None
    return max(snaps_of_mint[i][1], key=lambda x: (x.get("dex") != "pumpfun", ((x.get("vol") or {}).get("h1") or 0)))


def _chg(x):
    x = num(x)
    return None if x is None else math.log10(1 + min(max(x, -99.0), 100000.0) / 100)


def inputs(post, coin, pair):
    t, mc = post["posted"], num(post["ref_mc"])
    out = {"x_mc": math.log10(mc), "x_age": math.log10(max((t - coin["created"]) / 60, 0.5)),
           "x_grad": int(bool(coin.get("migrated")) and coin["migrated"] <= t)}
    if pair is None:
        return {**out, **{k: None for k in SNAP_INPUTS}}
    tx = (pair.get("tx") or {}).get("m5") or {}
    b, s = num(tx.get("buys")), num(tx.get("sells"))
    vol, liq = num((pair.get("vol") or {}).get("h1")), num(pair.get("liq"))
    chg = pair.get("chg") or {}
    out.update(x_h1=_chg(chg.get("h1")), x_m5=_chg(chg.get("m5")),
               x_vol=None if vol is None else math.log10(1 + vol / mc),
               x_liq=None if liq is None else min(liq / mc, 2.0),
               x_buy=b / (b + s) if b is not None and s is not None and b + s > 0 else None,
               x_tx=None if b is None or s is None else math.log10(1 + b + s),
               x_soc=float(len(pair.get("soc") or [])), x_web=1.0 if num(pair.get("web")) else 0.0)
    return out


class Design:
    """Missing values: the learn median, plus a 0/1 column for each input missing somewhere in learn."""

    def __init__(self, learn_rows, cols=INPUTS):
        self.cols = list(cols)
        self.med = {c: statistics.median([r[c] for r in learn_rows if r[c] is not None] or [0.0]) for c in self.cols}
        self.flags = [c for c in self.cols if any(r[c] is None for r in learn_rows)]
        self.columns = self.cols + [f"{c} missing" for c in self.flags]

    def matrix(self, rows):
        return np.array([[self.med[c] if r[c] is None else r[c] for c in self.cols] +
                         [1.0 if r[c] is None else 0.0 for c in self.flags] for r in rows], dtype=float)


# ---------------------------------------------------------------- contenders (section 6)

class Baseline:
    name = "baseline"

    def fit(self, rows, y):
        self.p = float(np.mean(y))
        return self

    def predict(self, rows):
        return [self.p] * len(rows)


def cell(row):
    return (bisect.bisect_right(MC_BANDS, row["mc"]), bisect.bisect_right(AGE_BANDS, row["age_min"]))


class Table:
    name = "table"

    def fit(self, rows, y):
        self.avg = float(np.mean(y))
        self.rare = sum(y) < MIN_POS
        self.n, self.pos = defaultdict(int), defaultdict(int)
        for r, v in zip(rows, y):
            self.n[cell(r)] += 1
            self.pos[cell(r)] += v
        return self

    def predict(self, rows):
        if self.rare:
            return [self.avg] * len(rows)
        return [(self.pos[cell(r)] + SHRINK * self.avg) / (self.n[cell(r)] + SHRINK) for r in rows]


class Logit:
    name = "logistic"

    def fit(self, rows, y):
        from sklearn.linear_model import LogisticRegression
        from sklearn.preprocessing import StandardScaler
        self.avg = float(np.mean(y))
        self.rare = sum(y) < MIN_POS
        if not self.rare:
            self.design = Design(rows)
            x = self.design.matrix(rows)
            self.scaler = StandardScaler().fit(x)
            self.model = LogisticRegression(C=C_LOGIT, penalty="l2", solver="lbfgs", max_iter=5000)
            self.model.fit(self.scaler.transform(x), np.asarray(y))
        return self

    def predict(self, rows):
        if self.rare:
            return [self.avg] * len(rows)
        return self.model.predict_proba(self.scaler.transform(self.design.matrix(rows)))[:, 1].tolist()


# ---------------------------------------------------------------- the bar (section 8)

def brier(p, y):
    return float(np.mean((np.asarray(p, dtype=float) - np.asarray(y, dtype=float)) ** 2))


def skill(p, base, y):
    b0 = brier(base, y)
    return 1 - brier(p, y) / b0 if b0 > 0 else float("nan")


def skill_bound(p, base, y, mints, n=N_BOOT, seed=SEED):
    """One-sided 95% lower bound: the 5th percentile of skill over resamples of the test posts by coin."""
    groups = defaultdict(list)
    for i, m in enumerate(mints):
        groups[m].append(i)
    groups = list(groups.values())
    p, base, y = (np.asarray(v, dtype=float) for v in (p, base, y))
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(n):
        idx = np.concatenate([groups[g] for g in rng.integers(0, len(groups), len(groups))])
        vals.append(skill(p[idx], base[idx], y[idx]))
    return float(np.nanpercentile(vals, 5))


def calibration(p, y, t):
    order = sorted(range(len(p)), key=lambda i: (p[i], t[i]))
    rows = []
    for g in np.array_split(np.array(order, dtype=int), CAL_GROUPS):
        if not len(g):
            continue
        mp, my = float(np.mean([p[i] for i in g])), float(np.mean([y[i] for i in g]))
        judged = len(g) >= CAL_MIN
        rows.append({"n": len(g), "said": mp, "real": my, "judged": judged, "ok": (not judged) or abs(mp - my) <= CAL_TOL})
    ok = sum(r["judged"] for r in rows) >= CAL_MIN_JUDGED and all(r["ok"] for r in rows)
    return ok, rows


def separation(p, y, t):
    order = sorted(range(len(p)), key=lambda i: t[i])
    half = len(order) // 2
    rows = []
    for name, h in (("older half", order[:half]), ("newer half", order[half:])):
        q = len(h) // 4
        ranked = sorted(h, key=lambda i: (-p[i], t[i]))
        top = float(np.mean([y[i] for i in ranked[:q]])) if q else float("nan")
        bot = float(np.mean([y[i] for i in ranked[-q:]])) if q else float("nan")
        rows.append({"half": name, "n": len(h), "q": q, "top": top, "bottom": bot,
                     "ok": bool(q) and top > bot and top >= SEP_RATIO * bot})
    return all(r["ok"] for r in rows), rows


def range_cover(top_x, ranges):
    return float(np.mean([lo <= x <= hi for x, (lo, hi) in zip(top_x, ranges)]))


def split(rows):
    rows = sorted(rows, key=lambda r: r["t"])
    k = (2 * len(rows)) // 3
    return rows[:k], rows[k:]


def judge(p, base, y, t, mints):
    s = skill(p, base, y)
    lb = skill_bound(p, base, y, mints)
    cal_ok, cal = calibration(p, y, t)
    sep_ok, sep = separation(p, y, t)
    c1 = bool(s > 0 and lb > 0)
    return {"skill": s, "skill_lb": lb, "brier": brier(p, y), "brier_base": brier(base, y), "C1": c1,
            "C2": cal_ok, "C3": sep_ok, "passed": c1 and cal_ok and sep_ok, "calibration": cal, "separation": sep,
            "rate": float(np.mean(y)), "said": float(np.mean(p)), "base": float(np.mean(base))}


# ---------------------------------------------------------------- the run

def build(d):
    posts, why = first_posts(d["posts"])
    rows, left_out = [], []
    for p in posts:
        m, t = p["mint"], p["posted"]
        coin, c1, c5 = d["coins"].get(m), d["c1"].get(m), d["c5"].get(m)
        if not coin or not coin.get("created"):
            why["no coin row"] = why.get("no coin row", 0) + 1
            continue
        ref = reference(c1, c5, t)
        if ref is None:
            why["no price at post"] = why.get("no price at post", 0) + 1
            left_out.append(p)
            continue
        if not covered(c1, c5, t):
            why["candles < 23 h after the post"] = why.get("candles < 23 h after the post", 0) + 1
            left_out.append(p)
            continue
        o = outcome(window(c1, c5, t, ref[1]), ref[0])
        nonstd = is_nonstandard(coin, c1, c5)
        row = {"mint": m, "t": t, "mc": num(p["ref_mc"]), "age_min": (t - coin["created"]) / 60,
               "band": p.get("band"), "bot_best": num(p.get("best")), "nonstd": int(nonstd),
               "first": o["first"], "dip_x": o["dip_x"], "single_x": o["single_x"],
               **labels(o, nonstd), **inputs(p, coin, snapshot(d["snaps"].get(m, []), t))}
        rows.append(row)
    return rows, why, left_out


def fit_all(kind, rows):
    return {lab: kind().fit(rows, [r[lab] for r in rows]) for lab in LABELS}


def ranges_for(learn):
    by = defaultdict(list)
    for r in learn:
        by[cell(r)].append(r["top_x"])
    every = [r["top_x"] for r in learn]

    def rng(r):
        xs = by.get(cell(r), [])
        xs = xs if len(xs) >= RANGE_MIN_CELL else every
        return float(np.percentile(xs, 25)), float(np.percentile(xs, 75))
    return rng, by


def run():
    sha = hashlib.sha256(PULL.read_bytes()).hexdigest()
    if sha != PULL_SHA256:
        sys.exit(f"the pull file is not the pinned one ({sha})")
    d = load()
    rows, why, left_out = build(d)
    learn, test = split(rows)

    # section 6: choose (b) or (c) on the learn's own newest third, by 2x Brier
    inner_fit, inner_check = learn[:(2 * len(learn)) // 3], learn[(2 * len(learn)) // 3:]
    y_ic = [r["y2"] for r in inner_check]
    inner = {k.name: brier(k().fit(inner_fit, [r["y2"] for r in inner_fit]).predict(inner_check), y_ic)
             for k in (Table, Logit)}
    inner["baseline"] = brier(Baseline().fit(inner_fit, [r["y2"] for r in inner_fit]).predict(inner_check), y_ic)
    winner = Table if inner["table"] <= inner["logistic"] else Logit
    models, base = fit_all(winner, learn), fit_all(Baseline, learn)

    # predictions for the test posts (labels read only below)
    pred = {lab: models[lab].predict(test) for lab in LABELS}
    basep = {lab: base[lab].predict(test) for lab in LABELS}
    rng, cells = ranges_for(learn)
    learn_p2 = models["y2"].predict(learn)
    lo20, hi80 = np.percentile(learn_p2, 20), np.percentile(learn_p2, 80)

    def sure(r, p2):
        if any(r[k] is None for k in SNAP_INPUTS) or len(cells.get(cell(r), [])) < RANGE_MIN_CELL:
            return "Low"
        return "High" if p2 <= lo20 or p2 >= hi80 else "Medium"

    t = [r["t"] for r in test]
    mints = [r["mint"] for r in test]
    res = {lab: judge(pred[lab], basep[lab], [r[lab] for r in test], t, mints) for lab in LABELS}
    rngs = [rng(r) for r in test]
    cover = range_cover([r["top_x"] for r in test], rngs)
    res["range"] = {"cover": cover, "passed": RANGE_OK[0] <= cover <= RANGE_OK[1]}
    how_sure = [sure(r, p2) for r, p2 in zip(test, pred["y2"])]

    with open(HERE / "test_predictions.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["mint", "posted_utc", "ref_mc", "age_min", "p2x", "p5x", "p10x", "p_dump", "range_lo", "range_hi",
                    "how_sure", "top_x", "y2", "y5", "y10", "dump_first", "nonstd", "band"])
        for r, i in zip(test, range(len(test))):
            w.writerow([r["mint"], time.strftime("%Y-%m-%d %H:%M", time.gmtime(r["t"])), round(r["mc"]),
                        round(r["age_min"], 1), *(round(pred[lab][i], 4) for lab in LABELS),
                        round(rngs[i][0], 3), round(rngs[i][1], 3), how_sure[i], round(r["top_x"], 3), r["y2"],
                        r["y5"], r["y10"], r["ydump"], r["nonstd"], r["band"] or ""])

    info = information(rows, learn, test, why, left_out, inner, winner, how_sure, d)
    out = {"run_utc": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()), "pull_sha256": sha, "winner": winner.name,
           "n": {"gradeable": len(rows), "learn": len(learn), "test": len(test)},
           "split_at_utc": time.strftime("%Y-%m-%d %H:%M", time.gmtime(test[0]["t"])),
           "results": res, "info": info}
    (HERE / "results.json").write_text(json.dumps(out, indent=1, default=float), encoding="utf-8")
    (HERE / "RESULT.md").write_text(report(out), encoding="utf-8")
    print(report(out))


def information(rows, learn, test, why, left_out, inner, winner, how_sure, d):
    def rates(rs):
        n = len(rs) or 1
        return {"n": len(rs), "2x held": sum(r["y2"] for r in rs) / n, "5x held": sum(r["y5"] for r in rs) / n,
                "10x held": sum(r["y10"] for r in rs) / n, "dump first": sum(r["ydump"] for r in rs) / n,
                "2x single candle": sum(r["single_x"] >= 2 for r in rs) / n,
                "5x single candle": sum(r["single_x"] >= 5 for r in rs) / n,
                "median top": float(np.median([r["top_x"] for r in rs])) if rs else None}
    bands = defaultdict(list)
    for r in test:
        if r["t"] >= V4_FROM and r["band"]:
            bands[r["band"]].append(r["y2"])
    old_left = [p for p in left_out if p["posted"] < PULLED_AT - 30 * 3600]
    best = [num(p.get("best")) for p in old_left]
    best_in = [r["bot_best"] for r in rows]
    return {
        "A left out": why,
        "B base rates": {"learn": rates(learn), "test": rates(test)},
        "C inner check (2x Brier)": {**inner, "winner": winner.name},
        "F non-standard curves": {"learn": sum(r["nonstd"] for r in learn), "test": sum(r["nonstd"] for r in test)},
        "G 2x by rating band (test, since 20 Oct 21:08 EDT)": {b: {"n": len(v), "2x": sum(v) / len(v)}
                                                               for b, v in sorted(bands.items())},
        "H how sure (test)": {k: how_sure.count(k) for k in ("High", "Medium", "Low")},
        "I left-out posts older than 30 h, bot's own 5-min checks": {
            "n": len(old_left), "share best >= 2x": (sum(1 for b in best if b and b >= 2) / len(best)) if best else None,
            "counted posts, share best >= 2x": sum(1 for b in best_in if b and b >= 2) / (len(best_in) or 1)},
        "snapshot found (test)": sum(1 for r in test if r["x_tx"] is not None or r["x_h1"] is not None) / (len(test) or 1),
    }


def pct(x):
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{100 * x:.1f}%"


def report(out):
    r = out["results"]
    g = r["y2"]
    verdict = ("**BACKTEST PASSED (2x gate).** Next: the forward test on 200 new posts (PREREG section 9)."
               if g["passed"] else "**FAILED: on the held-back posts it can't beat the average at 2x.**")
    lines = [f"# Callout top prediction: held-back test result ({out['run_utc']} UTC)", "",
             f"Rules: PREREG.md (locked before this run). Data sha256 {out['pull_sha256'][:16]}..; winner on the "
             f"learn part: **{out['winner']}**. Posts: {out['n']['gradeable']} gradeable = {out['n']['learn']} learn + "
             f"{out['n']['test']} test (test = posts from {out['split_at_utc']} UTC on).", "", verdict, "",
             "| label | real rate (test) | average it's compared to | skill | 95% lower bound | C1 beats average | "
             "C2 honest | C3 separates | passed |", "|---|---|---|---|---|---|---|---|---|"]
    names = {"y2": "2x (THE GATE)", "y5": "5x", "y10": "10x", "ydump": "dump first"}
    for lab in LABELS:
        x = r[lab]
        lines.append(f"| {names[lab]} | {pct(x['rate'])} | {pct(x['base'])} | {x['skill']:+.3f} | {x['skill_lb']:+.3f} | "
                     f"{'yes' if x['C1'] else 'no'} | {'yes' if x['C2'] else 'no'} | {'yes' if x['C3'] else 'no'} | "
                     f"**{'yes' if x['passed'] else 'no'}** |")
    lines += ["", f"Likely-top range: contains the real top for {pct(r['range']['cover'])} of test posts "
              f"(needs 40-60%): **{'passed' if r['range']['passed'] else 'failed'}**.", "",
              "## 2x: honest numbers (C2)", "", "| group | posts | said | really | judged | ok |", "|---|---|---|---|---|---|"]
    for i, c in enumerate(g["calibration"], 1):
        lines.append(f"| {i} | {c['n']} | {pct(c['said'])} | {pct(c['real'])} | {c['judged']} | {c['ok']} |")
    lines += ["", "## 2x: does it separate posts (C3)", "", "| half | posts | quarter | best quarter 2x | worst quarter 2x | ok |",
              "|---|---|---|---|---|---|"]
    for s in g["separation"]:
        lines.append(f"| {s['half']} | {s['n']} | {s['q']} | {pct(s['top'])} | {pct(s['bottom'])} | {s['ok']} |")
    lines += ["", "## Information only (never part of the bar)", "", "```", json.dumps(out["info"], indent=1, default=float), "```", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    run()
