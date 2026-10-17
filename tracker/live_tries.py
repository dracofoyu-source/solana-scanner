"""Stage 3: which frozen ideas alert live -- checked against their freeze and applied with the lab's own code.

The owner picks the live tries after a lab check (`python -m tracker.live_tries choose --freeze <id>`), which writes
data/lab/live.json. Every load re-checks everything the lab's `check` checks: the freeze file is the one `learn`
logged, the freeze was checked and the chosen tries passed, and the clue code, the test rules and the model files are
byte-for-byte the frozen ones. Any mismatch means no alerts and a plain reason. Tries whose clues aren't there on time
(trade ideas at 2 and 5 min without a trade feed) are listed as "not live", never run late. Nothing here trades.
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from tracker import lab
from tracker.config import DATA_DIR
from tracker.dataset import CLUE_COLUMNS

LIVE_FILE = "live.json"
FREE_MODE_TRADE_MOMENT = 10          # without a trade feed, trades exist only after the 10-minute download
ROW_COLS = list(CLUE_COLUMNS) + ["meta_trades_ok"]
LIVE_CODE = ("tracker/live_context.py", "tracker/live_tries.py")


def lab_dir_default():
    return DATA_DIR.parent / "lab"


def live_code_sha256():
    return lab._code_sha256(LIVE_CODE)


# What this process is running (hashed once, when it starts): a freeze must match the RUNNING code, and code changed on
# disk since the start (a merge without a restart) means no alerts until a restart.
RUNNING = {"clue": lab.clue_code_sha256(), "rules": lab.rules_sha256(), "live": live_code_sha256()}


# ---------------------------------------------------------------- plain words
CLUE_WORDS = {
    "instant": "creator bought the whole curve at launch", "graduated_by_t": "already graduated",
    "creator_buy_sol": "creator's own launch buy (SOL)", "creator_launches": "creator's earlier launches",
    "creator_graduated": "creator's earlier graduations", "creator_runners": "creator's earlier 10x coins",
    "same_name_1h": "same-name coins in the last hour", "same_name_6h": "same-name coins in the last 6 hours",
    "n_trades": "trades", "n_buys": "buys", "n_sells": "sells", "n_buyers": "different buyers",
    "n_sellers": "different sellers", "sol_in": "SOL bought", "sol_out": "SOL sold", "net_sol": "net SOL in",
    "buy_share": "share of trades that are buys", "price_x": "price change since launch (x)",
    "net_sol_last1m": "net SOL in, last minute", "net_sol_last3m": "net SOL in, last 3 minutes",
    "trades_last1m": "trades in the last minute", "trades_per_sol": "trades per SOL",
    "top1_share": "biggest holder's share", "top5_share": "top 5 holders' share", "top10_share": "top 10 holders' share",
    "creator_sold": "creator sold", "creator_sold_share": "share of the creator's coins sold",
    "snipers_2s": "snipers in the first 2 seconds", "sniper_sol_share": "snipers' share of SOL bought",
    "bot_trade_share": "share of trades by bot wallets", "proven_buyers": "buyers who were early in past 10x coins",
    "secs_to_sol5": "seconds to 5 SOL in", "secs_to_sol10": "seconds to 10 SOL in", "secs_to_sol20": "seconds to 20 SOL in",
    "secs_to_sol40": "seconds to 40 SOL in", "mc_usd": "market cap ($)", "liq_usd": "liquidity ($)",
    "m5_txns": "trades in the last 5 minutes (DexScreener)", "h1_vol": "volume in the last hour ($)",
    "chg_m5": "price change in the last 5 minutes (%)", "socials": "social links", "has_web": "has a website",
    "boosted": "paid DexScreener boost", "has_image": "has an image", "busy_by_t": "busy (30+ trades in 5 minutes)"}

_N = lambda v: f"{v:,.0f}"            # noqa: E731
_P = lambda v: f"{v:.0%}"             # noqa: E731
REASONS = {                            # one plain sentence per registered idea (research/HYPOTHESES.md)
    "H1": lambda v: f"Big buys: only {v:.1f} trades per SOL put in",
    "H2a": lambda v: f"Reached 10 SOL in {_N(v)} seconds", "H2b": lambda v: f"Reached 20 SOL in {_N(v)} seconds",
    "H3": lambda v: f"{_N(v)} different buyers",
    "H4a": lambda v: f"{v:+.1f} SOL net buying in the last minute",
    "H4b": lambda v: f"{v:+.1f} SOL net buying in the last 3 minutes",
    "H5": lambda v: f"Top 10 holders own only {_P(v)}", "H6": lambda v: "The creator hasn't sold",
    "H7a": lambda v: f"Only {_N(v)} snipers in the first 2 seconds",
    "H7b": lambda v: f"Snipers bought only {_P(v)} of the SOL", "H8": lambda v: f"Bots made only {_P(v)} of trades",
    "H9": lambda v: f"{_N(v)} buyers who were early in past 10x coins",
    "H10a": lambda v: "No other coin with this name in the last hour",
    "H10b": lambda v: "No other coin with this name in the last 6 hours",
    "H11a": lambda v: f"{_N(v)} social links", "H11b": lambda v: "Has a website", "H11c": lambda v: "Has an image",
    "H12a": lambda v: f"The creator graduated {_N(v)} earlier coins",
    "H12b": lambda v: f"The creator had {_N(v)} earlier 10x coins"}


def _num(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "missing"
    if abs(v) >= 100:
        return f"{v:,.0f}"
    return f"{v:.3g}"


INDICATOR = "missingindicator_"


def lr_top_clues(model, x, n=3):
    """The n inputs that pushed this coin's logistic-model score up the most: (clue, value) pairs, value = the clue's
    number, or "missing" / "known" when it is the model's was-it-missing input that pushed. x = one row of
    CLUE_COLUMNS floats. Names come from the imputer itself (it drops clues that were never seen in training)."""
    steps = model.named_steps
    z = np.asarray(model[:-1].transform(x))[0]
    contrib = z * steps["model"].coef_[0]
    names = list(steps["impute"].get_feature_names_out())
    out = []
    for i in [i for i in np.argsort(-contrib) if contrib[i] > 0][:n]:
        name = names[i]
        if name.startswith(INDICATOR):
            clue = name[len(INDICATOR):]
            out.append((clue, "missing" if pd.isna(x.iloc[0][clue]) else "known"))
        else:
            out.append((name, float(x.iloc[0][name])))
    return out


def reasons_for(t, row, score):
    """Plain-words reasons for one fired try on one row (a pandas Series)."""
    iid = t.idea.id
    if iid.startswith("H13"):
        if t.model_name == "lr":
            top = lr_top_clues(t.model, row[list(CLUE_COLUMNS)].to_frame().T.astype(float))
            return [f"Model score {score:.1%} (logistic; cut-off {t.threshold:.1%})"] + \
                   [f"Raises the score: {CLUE_WORDS.get(c, c)} = {v if isinstance(v, str) else _num(v)}" for c, v in top]
        return [f"Model score {score:.1%} (boosting model; cut-off {t.threshold:.1%}; no simple reasons)"]
    return [REASONS[iid](row[t.idea.clue])]


# ---------------------------------------------------------------- the live tries
class LiveTry:
    def __init__(self, entry, model=None):
        self.try_id = entry["try"]
        self.idea = lab.Idea(**entry["idea"])
        self.moment = entry["moment"]
        self.cutoff = entry.get("cutoff")
        self.threshold = entry["threshold"]
        self.model = model
        self.model_name = self.idea.id[3:] if self.idea.id.startswith("H13") else None

    def needs_trades(self):
        return self.idea.group == "trade"            # H1-H9 and the H13 models read trade clues

    def __repr__(self):
        return f"LiveTry({self.try_id})"


class LiveTries:
    """status: "none" (nothing chosen), "live", "not_live" (chosen, but none can run on time) or "refused"."""

    def __init__(self, status, message, freeze_id=None, tries=(), not_live=()):
        self.status, self.message, self.freeze_id = status, message, freeze_id
        self.tries, self.not_live = list(tries), list(not_live)

    @classmethod
    def load(cls, lab_dir=None, trade_feed=False, allow_synthetic=False):
        """Never raises: anything unexpected (a half-written log line, an old freeze format, a model that won't load
        after a library upgrade) means status "refused" with the reason, and no alerts."""
        try:
            return cls._load(Path(lab_dir or lab_dir_default()), trade_feed, allow_synthetic)
        except Exception as e:  # noqa: BLE001 -- no alerts is always the safe answer
            return cls("refused", f"No alerts: the live ideas couldn't be loaded ({type(e).__name__}: {str(e)[:200]}).")

    @classmethod
    def _load(cls, lab_dir, trade_feed, allow_synthetic):
        path = lab_dir / LIVE_FILE
        if not path.exists():
            return cls("none", "Nothing has passed the bar yet: no idea is live, so there are no alerts.")
        try:
            live = json.loads(path.read_text(encoding="utf-8"))
            fid, chosen = live["freeze"], live["tries"]
        except (OSError, ValueError, KeyError, TypeError):
            return cls("refused", f"{LIVE_FILE} can't be read: no alerts until it is chosen again.")
        try:
            fr, passed = verify_freeze(lab_dir, fid, allow_synthetic=allow_synthetic)
        except lab.FreezeMismatch as e:
            return cls("refused", f"No alerts: {e}", fid)
        if live.get("live_code_sha256") != RUNNING["live"]:
            return cls("refused", "No alerts: the live code (live_context.py / live_tries.py) is not the code these "
                                  "ideas were chosen with -- choose them again after checking it.", fid)
        chosen = passed if chosen == "all" else chosen
        bad = [t for t in chosen if t not in passed]
        if bad:
            return cls("refused", f"No alerts: {', '.join(bad)} did not pass freeze {fid}'s check.", fid)
        if not chosen:
            return cls("none", f"Nothing has passed the bar yet (freeze {fid}): no alerts.", fid)
        entries = {t["try"]: t for t in fr["tries"]}
        tries, not_live = [], []
        for tid in chosen:
            t = LiveTry(entries[tid])
            if t.needs_trades() and not trade_feed and t.moment < FREE_MODE_TRADE_MOMENT:
                not_live.append((tid, f"not live: needs the {t.moment}-minute trade feed (free mode has trades "
                                      f"only after the 10-minute download)"))
                continue
            if t.model_name:
                t.model = joblib.load(lab_dir / fid / f"model_T{t.moment}_{t.model_name}.joblib")
            tries.append(t)
        newer = [e.get("freeze") for e in lab._events(lab_dir) if e.get("event") == "check"
                 and e.get("time", 0) > live.get("chosen_at", 0) and e.get("freeze") != fid]
        note = f" A newer lab check exists (freeze {newer[-1]}): consider choosing again." if newer else ""
        if not tries:
            return cls("not_live", "Ideas passed, but none can run on time without a trade feed: no alerts." + note,
                       fid, (), not_live)
        return cls("live", f"{len(tries)} idea(s) live from freeze {fid}.{note}", fid, tries, not_live)

    def evaluate(self, rows):
        """rows: dicts with mint, moment and the row_for fields (None = missing). Returns (fired, scored) where
        fired = [{"mint", "moment", "try_id", "freeze_id", "score", "threshold", "reasons"}] and scored = {try_id: rows
        looked at}. Applied exactly as lab.check applies a frozen try: group, model score, alert_mask."""
        fired, scored = [], {}
        if not self.tries or not rows:
            return fired, scored
        df = pd.DataFrame(rows)
        for c in ROW_COLS:                                    # None -> NaN, as the lab reads its CSV; a missing column
            df[c] = pd.to_numeric(df[c], errors="coerce").astype(float) if c in df else np.nan   # is all-missing
        for t in self.tries:
            sub = df[df["moment"] == t.moment]
            g = lab.group(sub, t.idea.group)
            scored[t.try_id] = len(g)                         # the rows the lab measures this try against
            if t.model_name:
                g = g.copy()
                g[t.idea.clue] = lab.model_scores(t.model, g)
            mask = lab.alert_mask(g, t.idea, t.threshold)
            for i in mask[mask.astype(bool)].index:
                row = g.loc[i]
                score = float(row[t.idea.clue])
                fired.append({"mint": row["mint"], "moment": t.moment, "try_id": t.try_id, "freeze_id": self.freeze_id,
                              "score": score, "threshold": t.threshold, "reasons": reasons_for(t, row, score)})
        return fired, scored


def verify_freeze(lab_dir, fid, allow_synthetic=False):
    """(freeze dict, passed try ids) -- or FreezeMismatch with a plain reason. The same checks as lab.check, plus: the
    freeze was checked, and it isn't a made-up-coins freeze."""
    lab_dir = Path(lab_dir)
    fdir = lab_dir / fid
    if not (fdir / "freeze.json").exists():
        raise lab.FreezeMismatch(f"there is no freeze called {fid!r}")
    events = lab._events(lab_dir)
    learned = [e for e in events if e.get("event") == "learn" and e.get("freeze") == fid]
    if not learned or learned[-1].get("freeze_sha256") != lab._sha256_file(fdir / "freeze.json"):
        raise lab.FreezeMismatch("the freeze file was changed after learn (or it isn't in lab_log.jsonl)")
    fr = json.loads((fdir / "freeze.json").read_text(encoding="utf-8"))
    if fr.get("synthetic") and not allow_synthetic:
        raise lab.FreezeMismatch("that freeze was made on made-up coins")
    if lab.clue_code_sha256() != RUNNING["clue"] or lab.rules_sha256() != RUNNING["rules"]:
        raise lab.FreezeMismatch("the code on disk changed since the tracker started (a merge without a restart): "
                                 "restart the tracker first")
    if fr["rules_sha256"] != RUNNING["rules"]:
        raise lab.FreezeMismatch("the test rules (tracker/lab.py or tracker/money.py) changed since the freeze")
    if fr["clue_code_sha256"] != RUNNING["clue"]:
        raise lab.FreezeMismatch("the clue code (features.py / context.py / dataset.py or the config values they use) "
                                 "changed since the freeze: live clues would not be the ones that were tested")
    if fr.get("versions") != lab.library_versions():
        raise lab.FreezeMismatch(f"Python or its libraries differ from the freeze's ({fr.get('versions')} -> "
                                 f"{lab.library_versions()})")
    for name, sha in fr["model_sha256"].items():
        if not (fdir / name).exists() or lab._sha256_file(fdir / name) != sha:
            raise lab.FreezeMismatch(f"the frozen model file {name} changed or is missing")
    checks = [e for e in events if e.get("event") == "check" and e.get("freeze") == fid]
    if not checks:
        raise lab.FreezeMismatch(f"freeze {fid} was never checked")
    return fr, list(checks[-1].get("passed") or [])


def choose(lab_dir, fid, tries="all", allow_synthetic=False, note=None):
    """Write live.json after verifying the freeze; only tries that passed its check can be chosen."""
    lab_dir = Path(lab_dir)
    fr, passed = verify_freeze(lab_dir, fid, allow_synthetic=allow_synthetic)
    chosen = passed if tries == "all" else list(tries)
    bad = [t for t in chosen if t not in passed]
    if bad:
        raise lab.FreezeMismatch(f"{', '.join(bad)} did not pass freeze {fid}'s check")
    if live_code_sha256() != RUNNING["live"]:
        raise lab.FreezeMismatch("the live code on disk differs from the code this process runs: restart first")
    (lab_dir / LIVE_FILE).write_text(json.dumps({"freeze": fid, "tries": chosen, "chosen_at": time.time(),
                                                 "live_code_sha256": RUNNING["live"], "note": note}, indent=1),
                                     encoding="utf-8")
    lab._log(lab_dir, event="live_chosen", freeze=fid, tries=chosen, note=note)
    return chosen


def main(argv=None):
    ap = argparse.ArgumentParser(description="Which frozen ideas alert live (stage 3).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("choose", help="make the passing tries of a checked freeze live")
    c.add_argument("--freeze", required=True)
    c.add_argument("--tries", default="all", help="'all' (default) or comma-separated try ids")
    c.add_argument("--note")
    sub.add_parser("status", help="what is live now, and why")
    sub.add_parser("off", help="no live ideas (renames live.json)")
    a = ap.parse_args(argv)
    lab_dir = lab_dir_default()
    if a.cmd == "choose":
        tries = "all" if a.tries == "all" else [t.strip() for t in a.tries.split(",") if t.strip()]
        print("live:", ", ".join(choose(lab_dir, a.freeze, tries, note=a.note)) or "nothing (no try passed)")
    elif a.cmd == "off":
        p = lab_dir / LIVE_FILE
        if p.exists():
            p.rename(lab_dir / f"live.off.{time.strftime('%Y%m%d-%H%M%S')}.json")
        print("no live ideas")
    lt = LiveTries.load(lab_dir)
    print(f"status: {lt.status} -- {lt.message}")
    for t in lt.tries:
        print(f"  live: {t.try_id}")
    for tid, why in lt.not_live:
        print(f"  {tid}: {why}")


if __name__ == "__main__":
    sys.exit(main())
