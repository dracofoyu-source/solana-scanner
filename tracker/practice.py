"""Practice predictions (owner, 20 Oct: "start a prediction bot now with the data collected and keep improving it, so
I can see its progress"). LEARNING ONLY: a practice pick is never a buy signal, never a real alert, never shown to
Discord customers -- and nothing here trades.

A practice VERSION is a folder data/lab/practice/<vid>/ (vid like "P1-20261020": P + a number counting up + the day it
was trained) holding manifest.json and the lab's own model files (model_T10_gb.joblib, model_T10_lr.joblib). The
trainer writes a new version, then points data/lab/practice/current.json at it. The tracker's live part keeps the
current version loaded (PracticeWatch: re-read when current.json changes, and every 5 minutes), runs its tries on the
same rows the real ideas see, and writes the picks to their own book, data/v1/practice.db -- graded exactly like the
real alerts, so the owner can watch each version's results.

A practice version is not checked by the lab (that is why its picks are never real alerts). One check stays: it must
have been trained with this process's Python and libraries, because a saved model may not load right otherwise.

The top of this file is light (json, sqlite): the tracker's API reads the practice card without pandas or
scikit-learn. The loader imports them only when it runs (inside the live part, which has them loaded already).
"""
import json
import math
import re
import time
from pathlib import Path

PRACTICE_DIR = "practice"            # inside data/lab
CURRENT_FILE = "current.json"
MANIFEST_FILE = "manifest.json"
BOOK_FILE = "practice.db"            # inside data/v1, next to alerts.db
RECHECK_S = 300                      # current.json is re-read when it changes, and every 5 minutes anyway
LIVE_MOMENTS = (2, 5, 10)            # the minutes the live part scores coins at (scanner.LIVE_MAX_LATE_S)
# A safety valve for the server: a practice version whose cut-off is far too low would pick (and later grade) most busy
# coins. At 1% a try picks a few dozen coins a day; past this many in one UTC day its further picks that day are only
# counted ("capped" in practice.db's daily counters; /api/practice shows them), not saved. The live part reads the
# number per try back from practice.db itself, so a restart doesn't reset it.
MAX_PER_DAY = 500                    # per practice try
VID_RE = re.compile(r"^P(\d+)-[A-Za-z0-9_-]{1,40}$")
KINDS = ("low", "high", "eq0", "eq1", "ge1")
# The scorecard's words for practice picks: the lab never checked a practice version, so it is never "Proven"
PASSING = "Passing so far (practice)"
NO_VERSION = "No practice version running"
BASE_FROM = "this practice version's training data"
NOTE = "Practice picks: learning only, never a buy signal (the lab never checked these versions)."


def empty():
    """What /api/practice says when there is no practice data at all."""
    return {"current": None, "versions": [], "alerts": [], "by_version": [], "scorecard": None}


def practice_dir(lab_dir):
    return Path(lab_dir) / PRACTICE_DIR


# ---------------------------------------------------------------- reading the files (light)
def read_current(lab_dir):
    """The current version's id from current.json; None if it is missing, damaged or names no proper version id."""
    try:
        cur = json.loads((practice_dir(lab_dir) / CURRENT_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    vid = cur.get("version") if isinstance(cur, dict) else None
    return vid if isinstance(vid, str) and VID_RE.fullmatch(vid) else None


def read_manifest(lab_dir, vid):
    """One version's manifest.json, or None (missing, damaged, or not this version's)."""
    if not isinstance(vid, str) or not VID_RE.fullmatch(vid):
        return None
    try:
        man = json.loads((practice_dir(lab_dir) / vid / MANIFEST_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(man, dict) or man.get("version") != vid or not isinstance(man.get("tries"), list):
        return None
    return man


def read_manifests(lab_dir):
    """{vid: manifest} for every version folder whose manifest can be read."""
    try:
        names = [p.name for p in practice_dir(lab_dir).iterdir() if p.is_dir() and VID_RE.fullmatch(p.name)]
    except OSError:
        return {}
    out = {}
    for vid in names:
        man = read_manifest(lab_dir, vid)
        if man is not None:
            out[vid] = man
    return out


def _newest_first(vids, mans):
    def key(vid):
        man = mans.get(vid) or {}
        m = VID_RE.fullmatch(str(vid))
        n = man.get("n")
        n = n if isinstance(n, int) and not isinstance(n, bool) else int(m.group(1)) if m else -1
        t = man.get("trained_at")
        return n, t if isinstance(t, (int, float)) and not isinstance(t, bool) else 0, str(vid)
    return sorted(vids, key=key, reverse=True)


def _base(man):
    """A version's base rate: the runner share among its group's rows in its training data (its first try's)."""
    for e in (man or {}).get("tries") or []:
        b = ((e.get("learn") or {}) if isinstance(e, dict) else {}).get("base")
        if isinstance(b, (int, float)) and not isinstance(b, bool):
            return b
    return None


def _summary(man, current):
    out = {k: v for k, v in man.items() if k != "tries"}
    out["try_ids"] = [e["try"] for e in man["tries"] if isinstance(e, dict) and "try" in e]
    out["is_current"] = current
    return out


def read_picks(data_dir):
    """Every practice pick (the scorecard's columns, oldest first), read-only; [] before the first one."""
    from tracker.scorecard import CARD_COLS, _ro
    path = Path(data_dir) / BOOK_FILE
    if not path.exists():
        return []
    db = _ro(path)
    try:
        return [dict(r) for r in db.execute(f"SELECT {', '.join(CARD_COLS)} FROM alerts ORDER BY alert_ts, id")]
    finally:
        db.close()


def read_capped(data_dir):
    """{try_id: picks the daily safety cap dropped, all days} (MAX_PER_DAY), read-only; {} if none."""
    from tracker.scorecard import _ro
    path = Path(data_dir) / BOOK_FILE
    if not path.exists():
        return {}
    db = _ro(path)
    try:
        return {t: n for t, n in db.execute("SELECT try_id, SUM(n) FROM daily WHERE kind = 'capped' GROUP BY try_id")
                if n}
    finally:
        db.close()


def _first_per_coin(picks):
    """Each coin once: its earliest pick, whichever model made it (picks come oldest first)."""
    seen, out = set(), []
    for a in picks:
        if a["mint"] not in seen:
            seen.add(a["mint"])
            out.append(a)
    return out


def _practice_words(sc, why_off=None, capped=None):
    """scorecard.build()'s words made true for practice picks: the base rate comes from the version's own training
    data, a try that passes the bar is "Passing so far (practice)" -- never "Proven", the lab never checked it -- and
    with no practice version running the card says so (not "nothing has passed the bar"), with the tracker's reason
    when it gave one. capped: {try_id: picks the daily safety cap dropped}; each try says it ("capped", 0 if none)."""
    from tracker.scorecard import PROVEN_MIN
    capped = capped or {}
    for c in sc["ideas"]:
        c["base_from"] = BASE_FROM
        c["why"] = c["why"].replace("alerts", "practice picks")
        if c["status"] == "Proven":
            c["status"] = PASSING
            c["why"] += " -- practice only, not a buy signal"
        c["capped"] = capped.get(c["try"], 0)
        if c["capped"]:
            c["why"] += (f" (and {c['capped']} more picks were not saved: the daily safety cap of "
                         f"{MAX_PER_DAY} was reached, so this sample is cut short)")
    if sc["status"] == "Proven":
        sc["status"], sc["why"] = PASSING, (f"a practice try passes the bar on {PROVEN_MIN}+ graded practice picks -- "
                                            f"practice only, not a buy signal")
    elif sc["status"] == "Unproven":
        sc["why"] = f"no practice try has {PROVEN_MIN} graded practice picks that pass the bar"
    else:
        sc["status"] = NO_VERSION
        sc["why"] = (f"no practice version is running ({why_off}), so there are no new practice picks" if why_off
                     else "no practice version is running, so there are no new practice picks")
    sc["note"] = NOTE
    return sc


def running_state(cur, current, tracker):
    """(the version whose tries the scorecard shows as live, running, why_off). cur / current: what current.json
    names and its manifest. tracker: the live part's own practice state {"version": the version making practice picks
    or None, "why_off": plain words} (main.live_status); None = unknown (no live part given): current.json is trusted.
    running: is the version current.json names the one making picks (None = unknown); why_off: why not."""
    if tracker is None:
        return (cur if current is not None else None), None, None
    vid = tracker.get("version")
    if vid is not None and vid == cur:
        if current is not None:
            return vid, True, None
        return None, False, f"version {vid}'s {MANIFEST_FILE} can't be read"
    if vid is not None:
        return vid, False, f"the tracker is still running version {vid} (it re-reads {CURRENT_FILE} within 5 minutes)"
    return None, False, tracker.get("why_off") or "the tracker isn't making practice picks"


def card(data_dir, lab_dir, now=None, tracker=None):
    """Everything /api/practice shows except the list of latest picks (the API adds it): the current version's
    manifest, whether the tracker is really running it, every version (newest first), each version's results so far,
    and the scorecard of the practice tries -- the same bar as the real alerts, judged on practice picks, in practice
    words (_practice_words). Read-only.

    "current" is what current.json names; "running" / "why_off" say whether the tracker really makes picks with it
    (tracker: the live part's practice state, see running_state()). current.json naming a version doesn't mean the
    tracker could run it (other library versions, a broken model file): then its tries are not shown live and the
    scorecard says no practice version is running, with the tracker's reason.

    by_version counts each coin ONCE per version (its earliest pick, whichever model made it): "picks" = coins the
    version picked, and runners / hit / paper_usd ($50 per coin) are judged on those. Show these as the version's
    progress; each model on its own is in the scorecard's ideas. "capped" = picks the daily safety cap (MAX_PER_DAY
    per try) dropped instead of saving -- each model's counted -- so a version with capped > 0 is judged on a cut-short
    sample (the scorecard's ideas say it per try). The luck limit is shared by every practice try that has made picks
    (all versions so far, plus the running one's): over many retrains, one passing by luck stays rare."""
    from tracker import scorecard
    now = now or time.time()
    mans = read_manifests(lab_dir)
    picks = read_picks(data_dir)
    cur = read_current(lab_dir)
    current = mans.get(cur)
    live_vid, is_running, why_off = running_state(cur, current, tracker)
    if not mans and not picks:
        return dict(empty(), running=is_running, why_off=why_off)
    order = _newest_first(set(mans) | {a["freeze_id"] for a in picks}, mans)
    migrated = scorecard.migrated_of(data_dir, {a["mint"] for a in picks})
    sol = sorted(a["sol_usd"] for a in picks if a.get("sol_usd"))
    fallback = sol[len(sol) // 2] if sol else None
    freezes = {vid: {e["try"]: e for e in man["tries"] if isinstance(e, dict) and "try" in e}
               for vid, man in mans.items()}
    capped = read_capped(data_dir)
    by_version = []
    for vid in order:
        mine = _first_per_coin([a for a in picks if a["freeze_id"] == vid])
        base = _base(mans.get(vid))
        j = scorecard.judge(mine, base, migrated, fallback)
        by_version.append({"version": vid, "trained_through": (mans.get(vid) or {}).get("trained_through"),
                           "picks": len(mine), "graded": j["graded"], "runners": j["runners"], "hit": j["hit"],
                           "base": base, "paper_usd": j["paper_usd"], "no_price_data": j["no_price_data"],
                           "capped": sum(n for t, n in capped.items() if t.split(":", 1)[0] == vid)})
    live = {"freeze": live_vid, "tries": list(freezes[live_vid])} if live_vid in freezes else None
    tried = {(a["freeze_id"], a["try_id"]) for a in picks} | {(live_vid, t) for t in (live or {}).get("tries", [])}
    sc = scorecard.build(picks, live, freezes, migrated, now, fallback, luck_tries=len(tried))
    return {"current": current, "running": is_running, "why_off": why_off,
            "versions": [_summary(mans[v], v == cur) for v in order if v in mans],
            "alerts": [], "by_version": by_version, "scorecard": _practice_words(sc, why_off, capped)}


# ---------------------------------------------------------------- loading the current version (live part only)
def load(lab_dir, trade_feed=False, models=None):
    """The current practice version as LiveTries (freeze_id = the version id), so LiveTries.evaluate runs it exactly
    as it runs the real ideas. Never raises: status "none" (no version yet), "live", "not_live" (none of its tries can
    run on time) or "refused" with a plain reason -- and then no practice picks. models: {(file, mtime, size): model},
    kept between loads so unchanged model files aren't unpickled again."""
    from tracker.live_tries import LiveTries
    try:
        return _load(Path(lab_dir), trade_feed, models if models is not None else {})
    except Exception as e:  # noqa: BLE001 -- no practice picks is always the safe answer
        return LiveTries("refused", f"the practice version couldn't be loaded ({type(e).__name__}: {str(e)[:200]})")


def _model(path, cache):
    import joblib
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    if key not in cache:
        cache[key] = joblib.load(path)
    return cache[key]


def _probe():
    """One made-up row with every clue missing (busy, trades complete): a model that can't score it can't run live."""
    import pandas as pd
    from tracker.dataset import CLUE_COLUMNS
    row = {c: float("nan") for c in CLUE_COLUMNS}
    row.update(busy_by_t=1.0, meta_trades_ok=1.0)
    return pd.DataFrame([row])


def _load(lab_dir, trade_feed, models):
    from tracker import lab
    from tracker.live_tries import FREE_MODE_TRADE_MOMENT, REASONS, LiveTries, LiveTry
    pdir = practice_dir(lab_dir)
    if not (pdir / CURRENT_FILE).exists():
        return LiveTries("none", "no practice version yet")
    vid = read_current(lab_dir)
    if vid is None:
        return LiveTries("refused", f"{CURRENT_FILE} can't be read or names no proper version")
    if not (pdir / vid / MANIFEST_FILE).exists():
        return LiveTries("refused", f"version {vid} has no {MANIFEST_FILE}", vid)
    man = read_manifest(lab_dir, vid)
    if man is None:
        return LiveTries("refused", f"version {vid}'s {MANIFEST_FILE} can't be read", vid)
    have = lab.library_versions()
    if man.get("versions") != have:
        return LiveTries("refused", f"version {vid} was trained with other Python/library versions "
                                    f"({man.get('versions')} -> {have}): a saved model may not load right -- "
                                    f"train a new version on this machine", vid)

    def refuse(why):
        return LiveTries("refused", f"version {vid}: {why}", vid)
    tries, not_live, seen = [], [], set()
    for e in man["tries"]:
        try:
            t = LiveTry(e)
        except (KeyError, TypeError, AttributeError) as ex:
            return refuse(f"a damaged try in {MANIFEST_FILE} ({type(ex).__name__}: {str(ex)[:100]})")
        if not isinstance(t.try_id, str) or t.try_id in seen:
            return refuse(f"try {t.try_id!r} is listed twice or has no proper name")
        seen.add(t.try_id)
        thr = t.threshold
        if isinstance(thr, bool) or not isinstance(thr, (int, float)) or not math.isfinite(thr):
            return refuse(f"{t.try_id} has no usable cut-off")
        if t.idea.group not in ("trade", "all") or t.idea.kind not in KINDS:
            return refuse(f"{t.try_id} has an unknown group or kind")
        if t.model_name is None and (t.idea not in lab.IDEAS or t.idea.id not in REASONS):
            # the whole idea must be the lab's own (id, clue, kind, group): a known id on another clue would give
            # the pick a false reason (e.g. "The creator hasn't sold" for a coin picked on its buyer count)
            return refuse(f"{t.try_id}: not one of the lab's ideas ({t.idea.id} on {t.idea.clue})")
        if t.model_name is not None and (t.model_name not in lab.MODEL_NAMES or t.idea.kind != "high"
                                         or t.idea.clue != f"score_{t.model_name}"):
            return refuse(f"{t.try_id}: not one of the lab's models")
        if t.moment not in LIVE_MOMENTS:
            not_live.append((t.try_id, f"not live: coins are scored live only at {LIVE_MOMENTS} minutes"))
            continue
        if t.needs_trades() and not trade_feed and t.moment < FREE_MODE_TRADE_MOMENT:
            not_live.append((t.try_id, f"not live: needs the {t.moment}-minute trade feed (free mode has trades "
                                       f"only after the 10-minute download)"))
            continue
        if t.model_name:
            f = pdir / vid / f"model_T{t.moment}_{t.model_name}.joblib"
            if not f.exists():
                return refuse(f"the model file {f.name} is missing")
            t.model = _model(f, models)
            try:
                lab.model_scores(t.model, _probe())
            except Exception as ex:  # noqa: BLE001
                return refuse(f"the model file {f.name} doesn't run on the clue columns ({type(ex).__name__})")
        tries.append(t)
    if not tries:
        return LiveTries("not_live", f"version {vid}: none of its tries can run on time", vid, (), not_live)
    return LiveTries("live", f"version {vid}: {len(tries)} practice tries running", vid, tries, not_live)


class PracticeWatch:
    """Keeps the current practice version loaded for the live part: re-read when current.json changes, and every
    RECHECK_S anyway (model files that didn't change aren't unpickled again). check(now) -> LiveTries."""

    def __init__(self, lab_dir, trade_feed=False, log=print, loader=None):
        self.lab_dir, self.trade_feed, self.log = Path(lab_dir), trade_feed, log
        self.loader = loader or load
        self.tries = None
        self._stamp, self._at = None, None
        self._models = {}

    def check(self, now):
        p = practice_dir(self.lab_dir) / CURRENT_FILE
        try:
            st = p.stat()
            stamp = (st.st_mtime_ns, st.st_size)
        except OSError:
            stamp = None
        if self.tries is not None and stamp == self._stamp and 0 <= now - self._at < RECHECK_S:
            return self.tries
        before = (self.tries.status, self.tries.message) if self.tries else None
        self.tries = self.loader(self.lab_dir, trade_feed=self.trade_feed, models=self._models)
        in_use = {id(t.model) for t in self.tries.tries if t.model is not None}
        self._models = {k: m for k, m in self._models.items() if id(m) in in_use}    # only the version in use
        self._stamp, self._at = stamp, now
        if (self.tries.status, self.tries.message) != before:
            self.log(f"practice: {self.tries.status} -- {self.tries.message} (learning only, not a buy signal)")
        return self.tries
