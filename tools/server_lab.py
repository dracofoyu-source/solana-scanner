"""Lab work against the Candle server, run from the LAPTOP. Nothing here trades, and nothing here starts or stops a
service.

The tracker runs on the server (ubuntu@15.235.19.72): its data is ~/candle/solana-scanner/data/v1, the lab folder is
data/lab. The server has 2 CPUs and ~2 GB of free memory, so the dataset (needs > 1.4 GB) is built HERE from a copy of
the server's data, while learning, checking and loading models happen THERE (the server's Python is the one that reads
the frozen models later). The proven 19 Oct procedure, as commands:

    python tools/server_lab.py check-code             # clue code + test rules: laptop == server? (every run checks it)
    python tools/server_lab.py test-run [--go]        # the owner's clean lab test: the plan; --go runs it on the server
    python tools/server_lab.py test-run --resume FREEZE [--go]   # finishes a lab test whose check never ended
    python tools/server_lab.py practice-train [--go]  # PRACTICE model (learning only, not a buy signal); --go installs
    python tools/server_lab.py clean-up [--work NAME] # removes this tool's temp folders (a day old, not running)

The steps: the server copies its data (sqlite backup of tracker.db + the trades/snapshots/candles day files, one tar in
~/tmp/<work>) -> download + sha256 check -> the dataset is built here (~5 min) -> test-run: upload it, then the lab's
`learn` and `check` run on the server as low-priority, memory-capped one-off units (systemd-run) -> practice-train: the
lab's own models are fitted here on every counted coin, uploaded, checked on the server (same libraries, same scores),
and made current. Every server call goes through ONE runner function (run_local), so the tests fake the server with no
network. This same file runs the server's part (`python - remote <action> <json>`, sent over ssh).
"""
import argparse
import contextlib
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import traceback
from pathlib import Path
from urllib.parse import quote

if not __file__.startswith("<"):                     # on the laptop: import the tracker from this checkout
    _ROOT = Path(__file__).resolve().parents[1]
    if (_ROOT / "tracker").is_dir() and str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
else:
    _ROOT = None

ROOT = _ROOT
SERVER = "ubuntu@15.235.19.72"
HOME = "/home/ubuntu"
REPO = f"{HOME}/candle/solana-scanner"
DATA = f"{REPO}/data/v1"
LAB = f"{REPO}/data/lab"
PRACTICE = f"{LAB}/practice"
TMP = f"{HOME}/tmp"
PY = f"{HOME}/venv/bin/python"
KEY = (Path.home() / ".ssh" / "candle_server").as_posix()
SSH_OPTS = ("-i", KEY, "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=15",
            "-o", "ServerAliveCountMax=4")
STATUS_URL = "http://127.0.0.1:8790/api/status"
UNIT_PROPS = ("MemoryMax=1400M", "MemorySwapMax=1500M", "CPUWeight=20", "Nice=15")   # never crowds the tracker
UNIT_ENV = ("OMP_NUM_THREADS=1", f"HOME={HOME}", f"TMPDIR={TMP}")
UNIT_BUSY = ("active", "activating", "deactivating", "reloading")
UNIT_POLL_S, UNIT_MAX_S = 15, 4 * 3600
LIVE_WAIT_S, LIVE_POLL_S = 480, 20                  # after `choose`: the tracker should show the ideas within 8 min
DAY_KINDS = ("trades", "snapshots", "candles")
WORK_RE = re.compile(r"^server-lab-(\d{8}-\d{6})-(test|practice)$")
UNIT_RE = re.compile(r"^serverlab-(server-lab-\d{8}-\d{6}-(?:test|practice))-[a-z]+\.service$")
CLEAN_MIN_AGE_S = 24 * 3600                         # clean-up leaves younger folders alone: a run may still use them
BIG_COPIES = ("snap.tar", "tracker.db")             # after a failure these go (names starting so); the logs stay
VERSION_RE = re.compile(r"^P([1-9]\d*)-(\d{8})$")
FREEZE_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{4}$")   # a lab freeze, as lab.learn names it (date-time-4 hex)
DATASET_RE = re.compile(r"^dataset_all_[0-9A-Za-z_-]+\.csv\.gz$")
MARK = "SERVER_LAB_JSON "                           # the server's answer is the one stdout line starting with this
PRACTICE_MOMENT, PRACTICE_PCT = 10, 0.01            # practice: the 10-minute row, the top 1% of scores
MODEL_ORDER = ("gb", "lr")
SAME_LIBS = ("numpy", "pandas", "scikit-learn", "scipy", "joblib")   # Python's own patch version may differ
PROBE_ROWS, PROBE_TOL = 20, 1e-9
CHECK_KEYS = ("alerts_raw", "runners_raw", "hit", "base", "pnl_usd", "luck_p")
PRACTICE_WORDS = "PRACTICE / LEARNING ONLY -- not a buy signal, never shown to Discord customers"
TRAINING_ROWS = "training (in-sample)"
TRAINING_WORDS = ("The 'learn' numbers of each try are counted on the same coins it learned from, so they look better "
                  "than its picks after training will: they are not a hit rate. Its picks may also come more often "
                  "than 1 in 100 coins.")


class ToolError(Exception):
    """Something failed; the message is the plain reason."""


class Refused(ToolError):
    """A safety check said no: nothing (more) was done."""


class StillRunning(ToolError):
    """The laptop stopped waiting for a server step, but that step keeps going on the server."""


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _when(ts):
    return time.strftime("%a %d %b %H:%M", time.localtime(ts))


def default_note(now, how="test-run --go"):
    """The lab log / live.json note when --note isn't given: plain facts only, never words for the owner."""
    return f"no note given (tools/server_lab.py {how}, {time.strftime('%a %d %b %Y', time.localtime(now))})"


def resume_command(fid):
    return f"python tools/server_lab.py test-run --resume {fid} --go"


def work_age_s(name, now):
    """How long ago a work folder's run started, read from its name (the laptop's local time, as new_work names it).
    A name whose date can't be read counts as old."""
    m = WORK_RE.match(name)
    try:
        return now - time.mktime(time.strptime(m.group(1), "%Y%m%d-%H%M%S"))
    except (AttributeError, ValueError, OverflowError):
        return math.inf


# ================================================================ the server's part (run there over ssh)
def _work_dir(path):
    """One of this tool's work folders, <tmp>/server-lab-<date>-<time>-<kind>; anything else is refused."""
    p = Path(path)
    if not WORK_RE.match(p.name):
        raise Refused(f"{p} is not one of this tool's work folders")
    return p


def _in_work(path):
    p = Path(path)
    _work_dir(p.parent)
    return p


def r_fingerprints(a):
    from tracker import lab
    return {"clue": lab.clue_code_sha256(), "rules": lab.rules_sha256(), "versions": lab.library_versions()}


def r_snapshot(a):
    """A copy of the tracker's data for the dataset build: sqlite backup of tracker.db (read-only source) + the day
    files, in one tar. Read-only on the tracker's files; the tracker keeps running."""
    data, work = Path(a["data"]), _work_dir(a["work"])
    db = data / "tracker.db"
    if not db.is_file():
        raise ToolError(f"there is no tracker.db in {data}")
    dirs = [data / k for k in DAY_KINDS if (data / k).is_dir()]
    files = sum(f.stat().st_size for d in dirs for f in d.rglob("*") if f.is_file())
    need = 2 * db.stat().st_size + files + 500e6        # the database copy, the tar, and room to spare
    work.parent.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(work.parent).free
    if free < need:
        raise Refused(f"not enough free disk on the server for the copy ({free / 1e9:.1f} GB free, about "
                      f"{need / 1e9:.1f} GB needed)")
    work.mkdir()                                         # a new folder every run: two runs never mix
    t0 = snap_ts = time.time()
    copy = work / "tracker.db"
    src = sqlite3.connect("file:" + quote(db.as_posix(), safe="/:") + "?mode=ro", uri=True, timeout=30)
    dst = sqlite3.connect(copy)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    (work / "SNAPSHOT_TS").write_text(repr(snap_ts), encoding="utf-8")
    part, tar = work / "snap.tar.part", work / "snap.tar"
    with tarfile.open(part, "w") as tf:                 # the day files only grow: each is read up to its size now
        tf.add(work / "SNAPSHOT_TS", arcname="SNAPSHOT_TS")
        tf.add(copy, arcname="v1/tracker.db")
        for d in dirs:
            tf.add(d, arcname=f"v1/{d.name}")
    os.replace(part, tar)
    copy.unlink()
    return {"snapshot_ts": snap_ts, "tar": str(tar), "bytes": tar.stat().st_size, "sha256": _sha256(tar),
            "seconds": round(time.time() - t0, 1)}


def r_remove_file(a):
    p = _in_work(a["path"])
    if p.is_file():
        p.unlink()
        return {"removed": str(p)}
    return {"removed": None}


def r_freezes(a):
    """Every earlier lab freeze (data/lab/*/freeze.json) with its cut times."""
    out = []
    for f in sorted(Path(a["lab"]).glob("*/freeze.json")):
        try:
            fr = json.loads(f.read_text(encoding="utf-8"))
            out.append({"id": f.parent.name, "cuts": fr["cuts"], "synthetic": bool(fr.get("synthetic")),
                        "created": fr.get("created")})
        except (OSError, ValueError, KeyError, TypeError) as e:
            out.append({"id": f.parent.name, "error": f"{type(e).__name__}: {e}"})
    return {"freezes": out}


def r_freeze_state(a):
    """One lab freeze, read-only: its cut times, whether lab_log.jsonl shows its learn and its check, and the real
    freezes made after it (test-run --resume finishes only the newest lab test)."""
    from tracker import lab
    fid = a["freeze"]
    if not FREEZE_RE.match(fid):
        raise Refused(f"{fid!r} is not a lab freeze name (like 20261022-213000-1a2b)")
    every = r_freezes(a)["freezes"]
    me = next((f for f in every if f["id"] == fid), None)
    if me is None:
        raise Refused(f"there is no lab freeze {fid} on the server")
    if "error" in me:
        raise Refused(f"can't read the freeze {fid} ({me['error']}): look at it first")
    events = [e.get("event") for e in lab._events(a["lab"]) if e.get("freeze") == fid]
    newer = sorted(f["id"] for f in every if f["id"] > fid and not f.get("synthetic"))
    return {**me, "learned": "learn" in events, "checked": "check" in events, "newer": newer}


def r_new_work(a):
    """A new, empty work folder, for a run that copies no data (test-run --resume)."""
    work = _work_dir(a["work"])
    work.parent.mkdir(parents=True, exist_ok=True)
    work.mkdir()
    return {"work": str(work)}


def r_accept_dataset(a):
    """The uploaded dataset -> data/lab/<name>, only if it arrived intact (sha256)."""
    src, dest = _in_work(a["src"]), Path(a["dest"])
    if not DATASET_RE.match(dest.name):
        raise Refused(f"{dest.name} is not a dataset name")
    if dest.exists():
        raise Refused(f"{dest} is already there: a dataset is never replaced")
    if _sha256(src) != a["sha256"]:
        raise ToolError("the uploaded dataset is not the laptop's (sha256 differs): run again")
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    shutil.copyfile(src, part)
    os.replace(part, dest)
    src.unlink()
    return {"path": str(dest)}


def r_learn(a):
    """The lab's own learn. Fewer days than lab.MIN_LEARN_DAYS: the minimum is lifted for this run only, and the lab
    log says so (as the 19 Oct runner did); no lab file changes, so every fingerprint stays valid."""
    from tracker import lab
    lab_dir = Path(a["lab"])
    lab_dir.mkdir(parents=True, exist_ok=True)
    before = lab.MIN_LEARN_DAYS
    try:
        if a.get("min_days") is not None:
            lab._log(lab_dir, event="note", text=f"{a.get('note') or 'no note'}: this learn runs with the days so far "
                                                 f"(minimum lifted from {before} to {a['min_days']} days for this run "
                                                 f"only)")
            lab.MIN_LEARN_DAYS = float(a["min_days"])
        fid = lab.learn(Path(a["dataset"]), lab_dir)
    finally:
        lab.MIN_LEARN_DAYS = before
    fr = json.loads((lab_dir / fid / "freeze.json").read_text(encoding="utf-8"))
    return {"freeze": fid, "cuts": fr["cuts"], "counted_days": fr["counted_days"],
            "learn_report": str(lab_dir / fid / "learn_report.md")}


def r_check(a):
    from tracker import lab
    res = lab.check(Path(a["lab"]), a["freeze"])
    pick = lambda mm: {k: mm.get(k) for k in CHECK_KEYS} if mm else None     # noqa: E731
    return {"freeze": res["freeze"], "passed": res["passed"], "report": res["report"],
            "checked_before": res["checked_before"],
            "summary": [{"try": r["try"], "verdict": r["verdict"], "checkA": pick(r.get("checkA")),
                         "checkB": pick(r.get("checkB"))} for r in res["results"]]}


def r_result(a):
    """What a one-off unit left: its result file (None if it never wrote one) and the end of its log. The file is
    named "path", not "result": a "result" argument would make remote_main write this answer over that file."""
    p, log = _in_work(a["path"]), _in_work(a["log"])
    res = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
    tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-40:] if log.is_file() else []
    return {"result": res, "log_tail": tail}


def _version_numbers(practice):
    d = Path(practice)
    if not d.is_dir():
        return []
    return [int(m.group(1)) for m in (VERSION_RE.match(p.name) for p in d.iterdir()) if m]


def r_practice_versions(a):
    d = Path(a["practice"])
    names = sorted(p.name for p in d.iterdir() if VERSION_RE.match(p.name)) if d.is_dir() else []
    try:
        current = json.loads((d / "current.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        current = None
    return {"versions": names, "current": current}


def r_install_practice(a):
    """Checks an uploaded practice version (files intact, the server's own libraries, the tracker's reader accepts it,
    the server scores the probe rows exactly like the laptop), then moves it in and makes it current."""
    import joblib
    import pandas as pd
    from tracker import lab
    from tracker.dataset import CLUE_COLUMNS
    from tracker.live_tries import LiveTry
    src, practice, vid = _in_work(a["src"]), Path(a["practice"]), a["version"]
    m = VERSION_RE.match(vid)
    if not m or src.name != vid:
        raise Refused(f"{vid!r} is not a practice version name")
    shas = a["sha256"]
    if sorted(p.name for p in src.iterdir()) != sorted(shas):
        raise Refused("the uploaded version folder doesn't hold exactly the laptop's files")
    for name, sha in shas.items():
        if _sha256(src / name) != sha:
            raise ToolError(f"{name} didn't arrive intact (sha256 differs): run again")
    man = json.loads((src / "manifest.json").read_text(encoding="utf-8"))
    if man.get("version") != vid or man.get("n") != int(m.group(1)):
        raise Refused("the manifest's version doesn't match its folder")
    if man.get("versions") != lab.library_versions():
        raise Refused(f"the manifest's libraries {man.get('versions')} are not the server's {lab.library_versions()}")
    taken = _version_numbers(practice)
    if (practice / vid).exists() or (taken and max(taken) >= man["n"]):
        raise Refused(f"practice version {max(taken)} appeared on the server meanwhile: run again for a new number")
    probe = json.loads(_in_work(a["probe"]).read_text(encoding="utf-8"))
    if probe["columns"] != list(CLUE_COLUMNS):
        raise Refused("the laptop's clue columns are not the server's")
    rows = pd.DataFrame(probe["rows"], columns=probe["columns"]).astype(float)
    if not man.get("tries"):
        raise Refused("the manifest has no tries")
    for entry in man["tries"]:
        t = LiveTry(entry)                                   # the tracker's own reader must accept every entry
        model = joblib.load(src / f"model_T{t.moment}_{t.model_name}.joblib")
        got = [float(x) for x in model.predict_proba(rows)[:, 1]]
        want = probe["scores"][t.model_name]
        diff = max((abs(g - w) for g, w in zip(got, want)), default=0.0)
        if len(got) != len(want) or diff > PROBE_TOL:
            raise Refused(f"the server scores the {t.model_name} model differently from the laptop (by {diff:.2g}): "
                          "not installed")
    practice.mkdir(parents=True, exist_ok=True)
    part = practice / f".{vid}.part"
    if part.exists():
        shutil.rmtree(part)
    shutil.copytree(src, part)
    os.replace(part, practice / vid)
    current = {"version": vid, "set_at": time.time()}
    tmp = practice / f".current.{os.getpid()}.tmp"           # same folder, then one rename: never a half file
    tmp.write_text(json.dumps(current), encoding="utf-8")
    os.replace(tmp, practice / "current.json")
    return {"installed": str(practice / vid), "current": current, "probe_rows": len(rows)}


def r_tidy(a):
    """After a failed run: removes the big copies in its work folder (the data tar, the database copy, an uploaded
    dataset); the small logs, arguments and result files stay for a look."""
    work, removed = _work_dir(a["work"]), []
    if work.is_dir() and not work.is_symlink():
        for p in sorted(work.iterdir()):
            if p.is_file() and not p.is_symlink() and (p.name.startswith(BIG_COPIES) or DATASET_RE.match(p.name)):
                p.unlink()
                removed.append(p.name)
    return {"removed": removed}


def r_work_folders(a):
    root = Path(a["tmp"])
    return {"names": sorted(p.name for p in root.iterdir() if WORK_RE.match(p.name)) if root.is_dir() else []}


def r_clean(a):
    """Removes this tool's work folders in <tmp>, each by its exact name (the laptop picks which: see clean_up)."""
    root = Path(a["tmp"])
    names = a.get("names")
    if not isinstance(names, list):
        raise Refused("clean needs the exact folder names")
    removed = []
    for n in names:
        if not WORK_RE.match(n):
            raise Refused(f"{n!r} is not one of this tool's work folders")
        p = root / n
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p)
            removed.append(n)
    return {"removed": removed}


REMOTE_ACTIONS = {"fingerprints": r_fingerprints, "snapshot": r_snapshot, "remove-file": r_remove_file,
                  "freezes": r_freezes, "freeze-state": r_freeze_state, "new-work": r_new_work,
                  "accept-dataset": r_accept_dataset, "learn": r_learn, "check": r_check,
                  "result": r_result, "practice-versions": r_practice_versions,
                  "install-practice": r_install_practice, "tidy": r_tidy, "work-folders": r_work_folders,
                  "clean": r_clean}


def remote_main(argv, actions=None):
    """The server side: `<action> <json | @file>`. Prints one MARK line with the JSON answer; a step run as a one-off
    unit also writes it to its "result" file, so the laptop can read it after the unit ends."""
    if os.getcwd() not in sys.path:                      # the repo is the working folder on the server
        sys.path.insert(0, os.getcwd())
    actions = actions or REMOTE_ACTIONS
    a, rc = {}, 0
    try:
        raw = argv[1] if len(argv) > 1 else "{}"
        a = json.loads(Path(raw[1:]).read_text(encoding="utf-8") if raw.startswith("@") else raw)
        if argv[0] not in actions:
            raise ToolError(f"unknown server step {argv[0]!r}")
        res = actions[argv[0]](a)
    except Refused as e:
        res, rc = {"error": str(e), "refused": True}, 2
    except Exception as e:  # noqa: BLE001 -- the laptop gets the reason; the log gets the details
        traceback.print_exc()
        res, rc = {"error": f"{type(e).__name__}: {e}"}, 1
    if isinstance(a, dict) and a.get("result"):
        try:
            out = _in_work(a["result"])
            part = out.with_name(out.name + ".part")
            part.write_text(json.dumps(res), encoding="utf-8")
            os.replace(part, out)
        except (Refused, OSError) as e:
            res = {"error": f"{res.get('error', 'done')}; and its result file couldn't be written: {e}"}
            rc = rc or 1
    print(MARK + json.dumps(res), flush=True)
    return rc


# ================================================================ the laptop's part
def run_local(argv, cwd=None, stdin=None, timeout=None):
    """The ONE place this tool runs a command (ssh / scp): (exit code, output text, error text)."""
    try:
        r = subprocess.run(argv, cwd=cwd, input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
                           capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, "", f"timed out after {timeout} s"
    except OSError as e:
        return 127, "", f"could not start {argv[0]}: {e}"
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def _marked(out):
    for line in reversed(out.splitlines()):
        if line.startswith(MARK):
            return json.loads(line[len(MARK):])
    return None


class Server:
    """The server, reached only through `runner` (tests pass a fake)."""

    def __init__(self, runner=run_local, sleep=time.sleep, clock=time.time):
        self.runner, self.sleep, self.clock = runner, sleep, clock
        self._source = None

    def ssh(self, command, stdin=None, timeout=300):
        rc, out, err = self.runner(["ssh", *SSH_OPTS, SERVER, command], stdin=stdin, timeout=timeout)
        if rc != 0:
            raise ToolError(f"the server command failed (exit {rc}): {command[:160]}\n{(err or out).strip()[-1500:]}")
        return out

    def remote(self, action, args=None, timeout=300, nice=False):
        """Runs one server step of this file (sent over ssh) in the server's repo; returns its JSON answer."""
        if self._source is None:
            self._source = Path(__file__).read_bytes()
        prio = "nice -n 15 " if nice else ""
        cmd = f"cd {REPO} && {prio}{PY} - remote {action} {shlex.quote(json.dumps(args or {}))}"
        rc, out, err = self.runner(["ssh", *SSH_OPTS, SERVER, cmd], stdin=self._source, timeout=timeout)
        res = _marked(out)
        if res is None:
            raise ToolError(f"the server step '{action}' gave no answer (exit {rc}): {(err or out).strip()[-1500:]}")
        if "error" in res:
            raise (Refused if res.get("refused") else ToolError)(f"server step '{action}': {res['error']}")
        return res

    def _scp(self, args, cwd, timeout, what):
        rc, err = 0, ""
        for attempt in (1, 2):                            # Wi-Fi drops: one more try
            rc, _, err = self.runner(["scp", "-q", *SSH_OPTS, *args], cwd=str(cwd), timeout=timeout)
            if rc == 0:
                return
            if attempt == 1:
                self.sleep(10)
        raise ToolError(f"{what} failed twice (exit {rc}): {err.strip()[-800:]}")

    def get(self, remote_path, local_path, timeout=3600):
        """Download; the local side is a bare name in its own folder (no drive letter for scp to misread)."""
        local_path = Path(local_path)
        self._scp([f"{SERVER}:{remote_path}", local_path.name], local_path.parent, timeout,
                  f"downloading {remote_path}")

    def put(self, local_path, remote_path, timeout=1800, recursive=False):
        local_path = Path(local_path)
        self._scp([*(["-r"] if recursive else []), local_path.name, f"{SERVER}:{remote_path}"], local_path.parent,
                  timeout, f"uploading {local_path.name}")

    def run_unit(self, step, action, args, work, local_dir, max_s=UNIT_MAX_S):
        """Runs a heavy server step as a one-off systemd unit (capped memory, low CPU priority, its own log) and waits
        for it. Its arguments travel as a file (systemd would expand $ and % in command arguments)."""
        rwork = f"{TMP}/{work}"
        unit = f"serverlab-{work}-{step}"
        log, result, argf = f"{rwork}/{step}.log", f"{rwork}/{step}.result.json", f"{rwork}/{step}.args.json"
        lf = Path(local_dir) / f"{step}.args.json"
        lf.write_text(json.dumps({**args, "result": result}), encoding="utf-8")
        self.put(lf, argf, timeout=300)
        parts = ["sudo", "-n", "systemd-run", f"--unit={unit}", "--uid=ubuntu", "--gid=ubuntu",
                 "-p", f"WorkingDirectory={REPO}"]
        for p in UNIT_PROPS:
            parts += ["-p", p]
        parts += ["-p", f"StandardOutput=append:{log}", "-p", f"StandardError=append:{log}"]
        for e in UNIT_ENV:
            parts += ["-E", e]
        parts += [PY, "-u", f"{rwork}/server_lab.py", "remote", action, f"@{argf}"]
        self.ssh(" ".join(shlex.quote(x) for x in parts), timeout=120)
        deadline, misses, props = self.clock() + max_s, 0, {}
        while True:
            self.sleep(UNIT_POLL_S)
            try:
                out = self.ssh(f"systemctl show -p ActiveState -p Result {unit}", timeout=60)
                misses = 0
            except ToolError as e:
                misses += 1
                if misses >= 10:
                    raise StillRunning(f"lost the server while '{step}' runs there (it keeps going; log {log}): {e}")
                continue
            props = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
            if props.get("ActiveState") not in UNIT_BUSY:
                break
            if self.clock() > deadline:
                raise StillRunning(f"'{step}' still runs after {max_s / 3600:.0f} h; it keeps going on the server "
                                   f"(unit {unit}, log {log})")
        res = self.remote("result", {"path": result, "log": log})
        if props.get("Result", "success") != "success" or props.get("ActiveState") == "failed":
            with contextlib.suppress(ToolError):          # tidy: a failed one-off unit would stay listed
                self.ssh(f"sudo -n systemctl reset-failed {unit}", timeout=60)
        got = res["result"]
        if not got or "error" in got:
            why = got["error"] if got else (f"it stopped without an answer ({props.get('Result', '?')}; for "
                                            f"example out of memory)")
            raise ToolError(f"'{step}' failed on the server: {why}\nlast lines of {log}:\n" +
                            "\n".join(res["log_tail"]))
        return got

    def busy_works(self):
        """The work folders whose one-off server step (systemd unit serverlab-<work>-<step>) still runs."""
        out = self.ssh("systemctl list-units --all --plain --no-legend --type=service " + shlex.quote("serverlab-*"),
                       timeout=60)
        busy = set()
        for line in out.splitlines():
            parts = line.split()
            if parts[:1] == ["●"]:                    # a failed unit's dot, on older systemd versions
                parts = parts[1:]
            m = UNIT_RE.match(parts[0]) if len(parts) >= 3 else None
            if m and parts[2] in UNIT_BUSY:
                busy.add(m.group(1))
        return busy


# ---------------------------------------------------------------- plain helpers (tested on their own)
def min_days_for(span):
    """The lab's 7-day minimum, lifted to the days so far rounded DOWN to 0.1 (None: the normal rule applies)."""
    from tracker import lab
    if span >= lab.MIN_LEARN_DAYS:
        return None
    md = math.floor(span * 10) / 10
    if md > span:                                        # float rounding never lifts it above the real span
        md = round(md - 0.1, 1)
    if md <= 0:
        raise Refused(f"only {span:.2f} days of usable coins: too few to learn anything")
    return md


def clean_guard(learn_end, freezes):
    """(clean?, latest check-B end of the earlier real freezes, that freeze's id). Clean = the new learn period ends
    at or after every check period already looked at, so both new checks see only coins nobody has looked at.
    Freezes made on made-up coins never looked at real coins and don't count."""
    real = [f for f in freezes if not f.get("synthetic")]
    if not real:
        return True, None, None
    last = max(real, key=lambda f: f["cuts"]["checkB"][1])
    end = float(last["cuts"]["checkB"][1])
    return learn_end >= end, end, last["id"]


def earliest_clean_time(t0, checkb_end, lag_s, split0=None):
    """About when a new snapshot gives a clean run. learn end = t0 + split0 * (last counted launch + 1 - t0) must reach
    checkb_end; the last counted launch trails the snapshot by lag_s (labels need ~27 h), as in the latest build."""
    from tracker import lab
    split0 = split0 or lab.SPLIT[0]
    return t0 + (checkb_end - t0) / split0 - 1 + lag_s


def make_plan(dataset_path, freezes, snap_ts):
    from tracker import lab
    c = lab.counted(lab.read_dataset(dataset_path))
    if not len(c):
        raise Refused("the dataset has no usable coins yet")
    k = lab.cuts(c)
    span = lab.span_days(c)
    clean, end_b, fid = clean_guard(k["learn"][1], freezes)
    t0, lag = float(c["created"].min()), snap_ts - float(c["created"].max())
    return {"snapshot_ts": snap_ts, "rows": int(len(c)), "coins": int(c["mint"].nunique()), "span_days": span,
            "cuts": {p: [float(x) for x in v] for p, v in k.items()}, "clean": clean, "latest_checkB_end": end_b,
            "latest_freeze": fid, "freezes": len([f for f in freezes if not f.get("synthetic")]),
            "made_up_freezes": len([f for f in freezes if f.get("synthetic")]),
            "earliest_clean": None if clean else earliest_clean_time(t0, end_b, lag),
            "min_days": min_days_for(span)}


def plan_lines(p):
    k = p["cuts"]
    out = ["Lab test plan (nothing has been learned or looked at yet):",
           f"- data copied {_when(p['snapshot_ts'])}: {p['coins']:,} usable coins over {p['span_days']:.2f} days",
           f"- learn on coins launched {_when(k['learn'][0])} to {_when(k['learn'][1])} (the first 60%)",
           f"- check A: {_when(k['checkA'][0])} to {_when(k['checkA'][1])}",
           f"- check B: {_when(k['checkB'][0])} to {_when(k['checkB'][1])}"]
    if p["latest_freeze"]:
        out.append(f"- earlier lab runs: {p['freezes']}; the latest check B ended {_when(p['latest_checkB_end'])} "
                   f"(freeze {p['latest_freeze']})")
    else:
        out.append("- earlier lab runs: none")
    if p["made_up_freezes"]:
        out.append(f"- {p['made_up_freezes']} made-up-coin test freeze(s) ignored (they never saw real coins)")
    if p["clean"]:
        out.append("- clean: YES -- both checks look only at coins no earlier run has looked at")
    else:
        out.append(f"- clean: NO -- not clean yet: earliest clean time about {_when(p['earliest_clean'])}")
    md = p["min_days"]
    out.append("- 7-day minimum: kept (enough days)" if md is None else
               f"- 7-day minimum: lifted to {md:g} days for this run only (written in the lab log)")
    return out


def _bar_points(mm):
    from tracker import lab
    if not mm:
        return 0
    return sum([mm["alerts_raw"] >= lab.BAR_ALERTS, mm["hit"] is not None and mm["hit"] >= lab.BAR_HIT,
                mm["pnl_usd"] >= 0, mm["runners_raw"] >= lab.BAR_RUNNERS,
                mm["luck_p"] is not None and mm["luck_p"] < lab.LUCK_P])


def nearest_misses(summary, n=3):
    """The tries that met the most parts of the bar on both checks without passing (then the best paper result)."""
    miss = [s for s in summary if s["verdict"] != "pass" and s.get("checkA") and s.get("checkB")]
    key = lambda s: (-(_bar_points(s["checkA"]) + _bar_points(s["checkB"])),        # noqa: E731
                     -(s["checkA"]["pnl_usd"] + s["checkB"]["pnl_usd"]))
    return sorted(miss, key=key)[:n]


def _mm_text(mm):
    hit = f"{mm['hit']:.1%}" if mm.get("hit") is not None else "-"
    return f"{mm['alerts_raw']} alerts, {mm['runners_raw']} winning coins, hit {hit}, paper ${mm['pnl_usd']:+,.0f}"


def choose_command(fid, note):
    """The server command that makes a checked freeze's passing tries live (the tracker's own `choose`)."""
    return (f"cd {REPO} && {PY} -m tracker.live_tries choose --freeze {shlex.quote(fid)} --tries all "
            f"--note {shlex.quote(note)}")


def next_version(names, now):
    """(n, vid): one more than the highest P<n>-<date> folder already there; the date is the training day."""
    nums = [int(m.group(1)) for m in (VERSION_RE.match(x) for x in names) if m]
    n = max(nums, default=0) + 1
    return n, f"P{n}-{time.strftime('%Y%m%d', time.localtime(now))}"


def laptop_versions():
    from tracker import lab
    return lab.library_versions()


def check_libraries(laptop, server):
    """The practice models are pickled here but loaded there: the libraries must be the same versions (Python's own
    patch version may differ). Returns the SERVER's versions, which go into the manifest."""
    diff = [f"{k} {laptop.get(k)} here, {server.get(k)} on the server" for k in SAME_LIBS
            if laptop.get(k) != server.get(k)]
    if diff:
        raise Refused("the practice models are made on this laptop but run on the server, and these libraries differ: "
                      + "; ".join(diff) + ". Make them the same version first; nothing was trained.")
    return dict(server)


def train_practice(dataset_path, out_dir, vid, n, versions, now):
    """One practice version in out_dir/<vid>: the lab's own models (lab.fit_models) on EVERY counted coin at 10 min in
    the "trade" group -- no hold-out: the picks made after training are its out-of-sample test -- and a cut-off at the
    top 1% of the training rows' scores (lab.fit_threshold, as lab.learn sets H13 tries). Also writes <vid>.probe.json
    (a few rows + their scores) so the server can prove it scores exactly the same. Returns the manifest."""
    import joblib
    import numpy as np
    from tracker import lab
    from tracker.dataset import CLUE_COLUMNS
    c = lab.counted(lab.read_dataset(dataset_path))
    train = lab.group(c[c["moment"] == PRACTICE_MOMENT], "trade")
    seen = lab._model_rows(train)                        # the rows the models actually learn from
    if not len(seen) or seen["runner"].nunique() < 2:
        raise Refused("not enough coins (or no 10x coin yet) to learn from")
    models = lab.fit_models(train)
    vdir = Path(out_dir) / vid
    vdir.mkdir(parents=True)
    pick = np.unique(np.linspace(0, len(seen) - 1, min(PROBE_ROWS, len(seen))).astype(int))
    probe_rows = seen.iloc[pick][list(CLUE_COLUMNS)].astype(float)
    probe = {"columns": list(CLUE_COLUMNS), "scores": {},
             "rows": [[None if math.isnan(v) else float(v) for v in r] for r in probe_rows.itertuples(index=False)]}
    tries, skipped = [], []
    for name in MODEL_ORDER:
        model = models.get(name)
        if model is None or isinstance(model, str):
            skipped.append(f"{name}: {model}")
            continue
        idea = lab.Idea(f"H13{name}", f"score_{name}", "high", "trade")
        g = lab.group(train, idea.group).copy()
        g[idea.clue] = lab.model_scores(model, g)
        thr = lab.fit_threshold(g, idea, PRACTICE_PCT)
        if thr is None:
            skipped.append(f"{name}: no scores")
            continue
        joblib.dump(model, vdir / f"model_T{PRACTICE_MOMENT}_{name}.joblib")
        mask = lab.alert_mask(g, idea, thr)
        tries.append({"try": f"{vid}:H13{name}@T{PRACTICE_MOMENT}/{lab._pct_label(PRACTICE_PCT)}",
                      "idea": idea._asdict(), "moment": PRACTICE_MOMENT, "cutoff": round(PRACTICE_PCT * 100),
                      "threshold": float(thr), "learn_rows": TRAINING_ROWS,      # as the lab's own "learn_rows"
                      "learn": {"base": lab.base_rate(g), "alerts": int(mask.sum()),
                                "runners": int((g.loc[mask.astype(bool), "runner"] == 1).sum())}})
        probe["scores"][name] = [float(x) for x in model.predict_proba(probe_rows)[:, 1]]
    if not tries:
        shutil.rmtree(vdir)
        raise Refused("no practice model could be trained: " + "; ".join(skipped))
    runners = int(seen.loc[seen["runner"] == 1, "mint"].nunique())
    first, last = float(seen["created"].min()), float(seen["created"].max())
    note = (f"{PRACTICE_WORDS}. Learned from all {seen['mint'].nunique():,} counted coins busy at {PRACTICE_MOMENT} "
            f"minutes, launched {_when(first)} to {_when(last)} ({runners} ran 10x). No hold-out: only picks made "
            f"after training test it. {TRAINING_WORDS}" + (f" Not trained: {'; '.join(skipped)}." if skipped else ""))
    manifest = {"version": vid, "n": int(n), "trained_at": float(now), "trained_through": last, "rows": int(len(seen)),
                "coins": int(seen["mint"].nunique()), "runners": runners, "versions": dict(versions), "note": note,
                "tries": tries}
    (vdir / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    (Path(out_dir) / f"{vid}.probe.json").write_text(json.dumps(probe), encoding="utf-8")
    return manifest


def _free_name(folder, stem, ext):
    p = Path(folder) / f"{stem}{ext}"
    i = 2
    while p.exists():
        p = Path(folder) / f"{stem}-{i}{ext}"
        i += 1
    return p


def _default_builder(*args, **kw):
    from tracker.dataset import build_dataset
    return build_dataset(*args, **kw)


# ---------------------------------------------------------------- the commands
class Tool:
    def __init__(self, server=None, say=print, clock=time.time, sleep=time.sleep, builder=None, work_root=None,
                 research_dir=None):
        self.server = server or Server(sleep=sleep, clock=clock)
        self.say, self.clock, self.sleep = say, clock, sleep
        self.builder = builder or _default_builder
        self.work_root = Path(work_root or Path(tempfile.gettempdir()) / "candle-server-lab")
        self.research_dir = Path(research_dir or ROOT / "research")

    # ---- shared steps
    def check_code(self):
        from tracker import lab
        here = {"clue": lab.clue_code_sha256(), "rules": lab.rules_sha256()}
        there = self.server.remote("fingerprints")
        words = {"clue": "clue code (features.py / context.py / dataset.py + the config values they use)",
                 "rules": "test rules (lab.py / money.py)"}
        for k in ("clue", "rules"):
            self.say(f"{words[k]}: laptop {here[k][:16]}, server {there[k][:16]} -> "
                     f"{'same' if here[k] == there[k] else 'DIFFERENT'}")
        bad = [words[k] for k in ("clue", "rules") if here[k] != there[k]]
        if bad:
            raise Refused(f"the laptop's and the server's {' and '.join(bad)} differ: the laptop would build or learn "
                          "with other code than the server runs. Bring both to the same code first; nothing was done.")
        return there

    def new_work(self, kind):
        t = int(self.clock())
        while True:
            name = f"server-lab-{time.strftime('%Y%m%d-%H%M%S', time.localtime(t))}-{kind}"
            if not (self.work_root / name).exists():
                return name
            t += 1

    def snapshot_and_build(self, work):
        local = self.work_root / work
        local.mkdir(parents=True)
        self.say("Copying the server's data (database + trade/snapshot/candle day files; read-only there) ...")
        snap = self.server.remote("snapshot", {"data": DATA, "work": f"{TMP}/{work}"}, timeout=3600, nice=True)
        self.say(f"  server copy: {snap['bytes'] / 1e6:,.0f} MB in {snap['seconds']:.0f} s; downloading ...")
        free = shutil.disk_usage(local).free
        if free < 2.2 * snap["bytes"]:
            raise Refused(f"not enough free disk on this laptop ({free / 1e9:.1f} GB free, about "
                          f"{2.2 * snap['bytes'] / 1e9:.1f} GB needed)")
        tar = local / "snap.tar"
        self.server.get(snap["tar"], tar)
        if _sha256(tar) != snap["sha256"]:
            raise ToolError("the downloaded copy is not the server's (sha256 differs): run again")
        self.server.remote("remove-file", {"path": snap["tar"]})
        copy = local / "copy"
        with tarfile.open(tar) as tf:
            tf.extractall(copy, filter="data")
        tar.unlink()
        snap_ts = float((copy / "SNAPSHOT_TS").read_text(encoding="utf-8").strip())
        out = local / f"dataset_all_{time.strftime('%Y-%m-%d_%H%M', time.localtime(snap_ts))}.csv.gz"
        self.say("Building the dataset on this laptop (about 5 minutes) ...")
        t0 = time.time()
        self.builder(copy / "v1", out, 0, snap_ts, now=snap_ts)
        shutil.rmtree(copy)
        self.say(f"  dataset {out.name}: {out.stat().st_size / 1e6:.1f} MB in {time.time() - t0:.0f} s")
        return out, snap_ts

    def drop_work(self, work, keep_local=False):
        try:
            self.server.remote("clean", {"tmp": TMP, "names": [work]})
        except ToolError as e:
            self.say(f"(couldn't remove the server's temp folder {work}: {e}; `clean-up` removes it later)")
        p = self.work_root / work
        if not keep_local and p.is_dir() and not p.is_symlink():
            shutil.rmtree(p)

    def tidy_work(self, work):
        """After a failure: the big copies go (the server's data tar, database copy and uploaded dataset; this laptop's
        tar and unpacked copy), so failed daily runs never pile up gigabytes. The small logs and results stay."""
        try:
            self.server.remote("tidy", {"work": f"{TMP}/{work}"})
        except Exception as e:  # noqa: BLE001 -- the run's own error is the one to show; this only tidies
            self.say(f"(couldn't remove the big copies in the server's temp folder {work}: {e}; `clean-up` removes "
                     "the folder later)")
        local = self.work_root / work
        if local.is_dir() and not local.is_symlink():
            for p in local.iterdir():
                with contextlib.suppress(OSError):
                    if p.name == "copy" and p.is_dir() and not p.is_symlink():
                        shutil.rmtree(p)
                    elif p.name.startswith(BIG_COPIES) and p.is_file():
                        p.unlink()

    def _run(self, kind, body):
        work = self.new_work(kind)
        try:
            rc, keep_local = body(work)
        except Refused:
            self.drop_work(work)
            raise
        except BaseException:
            self.tidy_work(work)
            self.say(f"Kept the small temp files for a look ({work}; the big data copies were removed). "
                     "`python tools/server_lab.py clean-up` removes them once they are a day old.")
            raise
        self.drop_work(work, keep_local=keep_local)
        return rc

    # ---- test-run
    def test_run(self, go=False, note=None, resume=None):
        note = note or default_note(self.clock(), "test-run --resume" if resume else "test-run --go")
        if resume is not None and not FREEZE_RE.match(resume):
            raise Refused(f"{resume!r} is not a lab freeze name (like 20261022-213000-1a2b)")
        self.check_code()
        if resume is not None:
            return self.resume_test(resume, go, note)
        return self._run("test", lambda work: self._test_run(work, go, note))

    def resume_test(self, fid, go, note):
        """A lab test whose learn ended but whose check never did (out of memory, or the laptop lost the server):
        check A and B on that same freeze, then the result, choose and the reports, exactly as test-run --go ends.
        No new learn and no new freeze. Only for the newest real freeze, and never for a checked one."""
        st = self.server.remote("freeze-state", {"lab": LAB, "freeze": fid})
        if st.get("synthetic"):
            raise Refused(f"freeze {fid} was made on made-up coins: it is not a lab test")
        if not st["learned"]:
            raise Refused(f"freeze {fid} has no 'learn' line in lab_log.jsonl (its learn never ended): run a new "
                          "test-run instead")
        if st["checked"]:
            raise Refused(f"freeze {fid} was already checked (lab_log.jsonl); its result is {LAB}/{fid}/report.md. "
                          "--resume only finishes a lab test whose check never ended; nothing was run")
        if st["newer"]:
            raise Refused(f"newer lab freezes are on the server ({', '.join(st['newer'])}): only the newest lab test "
                          "can be finished; nothing was run")
        busy = self.server.busy_works()
        if busy:
            raise Refused(f"a step of this tool still runs on the server ({', '.join(sorted(busy))}): wait until it "
                          "ends, then run this again; nothing was run")
        k = st["cuts"]
        self.say(f"Lab freeze {fid}: its learn ended, its check never did.")
        self.say(f"- learned on coins launched {_when(k['learn'][0])} to {_when(k['learn'][1])}")
        self.say(f"- check A: {_when(k['checkA'][0])} to {_when(k['checkA'][1])}")
        self.say(f"- check B: {_when(k['checkB'][0])} to {_when(k['checkB'][1])}")
        if not go:
            self.say("Dry run: nothing was checked. Add --go to run check A and check B on the server now (the "
                     "passing tries are then made live, as test-run --go does).")
            return 0
        return self._run("test", lambda work: self._resume(work, fid, note))

    def _resume(self, work, fid, note):
        rwork, local = f"{TMP}/{work}", self.work_root / work
        local.mkdir(parents=True)
        self.server.remote("new-work", {"work": rwork})
        self.server.put(Path(__file__), f"{rwork}/server_lab.py")
        return self._check_and_finish(work, fid, note)

    def _test_run(self, work, go, note):
        dataset, snap_ts = self.snapshot_and_build(work)
        freezes = self.server.remote("freezes", {"lab": LAB})["freezes"]
        bad = [f for f in freezes if "error" in f]
        if bad:
            raise Refused(f"can't read the earlier freeze {bad[0]['id']} on the server ({bad[0]['error']}): look at "
                          "it first")
        plan = make_plan(dataset, freezes, snap_ts)
        for line in plan_lines(plan):
            self.say(line)
        if not plan["clean"]:
            raise Refused(f"not clean yet: earliest clean time about {_when(plan['earliest_clean'])}")
        if not go:
            self.say("Dry run: nothing was uploaded, learned or checked. Add --go to run it on the server.")
            return 0, False
        rwork, local = f"{TMP}/{work}", self.work_root / work
        self.say("Uploading the dataset ...")
        self.server.put(dataset, f"{rwork}/{dataset.name}")
        dest = self.server.remote("accept-dataset", {"src": f"{rwork}/{dataset.name}", "sha256": _sha256(dataset),
                                                     "dest": f"{LAB}/{dataset.name}"})["path"]
        self.server.put(Path(__file__), f"{rwork}/server_lab.py")
        self.say("Learning on the server (low priority, memory-capped; can take a while) ...")
        try:
            learned = self.server.run_unit("learn", "learn", {"dataset": dest, "lab": LAB,
                                                              "min_days": plan["min_days"], "note": note}, work, local)
        except StillRunning as e:
            raise StillRunning(f"{e}\nIf that learn ends on the server, its freeze id is in {rwork}/learn.result.json; "
                               f"then `{resume_command('<that freeze id>')}` finishes this lab test (no new "
                               "learn).") from e
        fid = learned["freeze"]
        self.say(f"  freeze {fid}")
        if [round(x) for x in learned["cuts"]["learn"]] != [round(x) for x in plan["cuts"]["learn"]]:
            self.say("  NOTE: the server's learn period differs from the plan's -- read the learn report")
        return self._check_and_finish(work, fid, note)

    def _check_and_finish(self, work, fid, note):
        """check A + B on the server, then the result, choose (the passing tries go live) and the reports."""
        self.say("Checking on the server (check A, then check B) ...")
        try:
            checked = self.server.run_unit("check", "check", {"lab": LAB, "freeze": fid}, work, self.work_root / work)
        except StillRunning as e:
            raise StillRunning(f"{e}\nThe learn part is done (freeze {fid}) and its check keeps going on the server. "
                               f"If the check ends with a result, read {LAB}/{fid}/report.md: tries that passed are "
                               f"NOT live yet, and this server command makes them live: {choose_command(fid, note)}\n"
                               f"If it stops without a result: `{resume_command(fid)}` finishes this lab test (no "
                               "new learn).") from e
        except ToolError as e:
            raise type(e)(f"{e}\nThe learn part is done (freeze {fid}); only its check failed. To finish this lab "
                          f"test without learning again: `{resume_command(fid)}`") from e
        # the order matters: the result first (nothing after this may hide it), then choose, then the reports
        passed, summary = checked["passed"], checked["summary"]
        self.say("")
        self.say(f"Lab test {fid}: {len(passed)} of {len(summary)} tries passed the bar on both checks.")
        if passed:
            self.say("Passed the bar: " + ", ".join(passed))
        else:
            self.say("Nothing passed in this test; the live ideas (if any) are unchanged.")
        misses = nearest_misses(summary)
        if misses:
            self.say("Nearest misses:")
            for s in misses:
                self.say(f"  {s['try']} ({s['verdict']}): A {_mm_text(s['checkA'])}; B {_mm_text(s['checkB'])}")
        not_chosen = None
        if passed:
            try:
                live = self.make_live(fid, note)
            except ToolError as e:
                not_chosen = e
                self.say(f"Making them live ideas FAILED ({e}).\nRun this on the server by hand to make them live:\n"
                         f"  {choose_command(fid, note)}")
            else:
                self.say("Passed (now chosen as live ideas): " + ", ".join(passed))
                self.say("The tracker shows them live." if live else "The tracker does NOT show them live yet: look "
                         "at /api/status and `python -m tracker.live_tries status` on the server.")
        self.copy_reports(fid)
        if not_chosen is not None:
            raise ToolError(f"the lab test ran ({len(passed)} passed), but they were NOT made live: {not_chosen}\n"
                            f"Run this on the server by hand: {choose_command(fid, note)}")
        return 0, False

    def copy_reports(self, fid):
        """The check and learn reports -> research/ here. A failed download is only a warning: they stay on the
        server, and nothing else depends on them."""
        day = time.strftime("%Y-%m-%d", time.localtime(self.clock()))
        saved, missed = [], []
        for src, tag in (("report.md", "report"), ("learn_report.md", "learn")):
            try:
                self.research_dir.mkdir(parents=True, exist_ok=True)
                dest = _free_name(self.research_dir, f"lab-run-{day}-{tag}", ".md")
                try:
                    self.server.get(f"{LAB}/{fid}/{src}", dest, timeout=300)
                except ToolError:
                    with contextlib.suppress(OSError):          # never leave a half-downloaded file
                        dest.unlink(missing_ok=True)
                    raise
                saved.append(dest)
            except (ToolError, OSError) as e:
                missed.append(f"{LAB}/{fid}/{src}")
                self.say(f"WARNING: couldn't download {src} ({str(e).splitlines()[0]})")
        if saved:
            self.say("Reports saved here (not committed): " + ", ".join(str(p) for p in saved))
        if missed:
            self.say("These reports stay on the server (copy them later): " + ", ".join(missed))
        return saved

    def make_live(self, fid, note):
        out = self.server.ssh(choose_command(fid, note), timeout=600)
        self.say(out.strip())
        deadline = self.clock() + LIVE_WAIT_S
        while True:
            try:
                st = json.loads(self.server.ssh(f"curl -s --max-time 10 {STATUS_URL}", timeout=60) or "{}")
            except (ToolError, ValueError):
                st = {}
            live = (st.get("live") or {}) if isinstance(st, dict) else {}
            if (live.get("ideas") or 0) > 0:
                self.say(f"The tracker shows {live['ideas']} live idea(s): {live.get('text')}")
                return True
            if self.clock() >= deadline:
                self.say(f"After {LIVE_WAIT_S // 60} minutes the tracker still shows no live ideas "
                         f"({live.get('text', 'no answer')}).")
                return False
            self.sleep(LIVE_POLL_S)

    # ---- practice-train
    def practice_train(self, go=False):
        there = self.check_code()
        versions = check_libraries(laptop_versions(), there["versions"])
        busy = self.server.busy_works()
        if busy:                                       # a lab test's learn / check: never copy data next to it
            raise Refused(f"a step of this tool still runs on the server ({', '.join(sorted(busy))}): the practice "
                          "model waits for it; nothing was done (the next daily run trains as usual)")
        listing = self.server.remote("practice-versions", {"practice": PRACTICE})
        n, vid = next_version(listing["versions"], self.clock())
        return self._run("practice", lambda work: self._practice(work, go, n, vid, versions))

    def _practice(self, work, go, n, vid, versions):
        dataset, _ = self.snapshot_and_build(work)
        local = self.work_root / work
        self.say(f"Training practice version {vid} on every counted coin ({PRACTICE_WORDS}) ...")
        manifest = train_practice(dataset, local, vid, n, versions, self.clock())
        self.say(json.dumps(manifest, indent=1))
        if not go:
            self.say(f"Dry run: {vid} was made only on this laptop ({local / vid}); nothing was uploaded. "
                     "Add --go to install it on the server.")
            return 0, True
        rwork = f"{TMP}/{work}"
        shas = {p.name: _sha256(p) for p in sorted((local / vid).iterdir())}
        self.say("Uploading the practice version ...")
        self.server.put(local / vid, f"{rwork}/{vid}", recursive=True)
        self.server.put(local / f"{vid}.probe.json", f"{rwork}/{vid}.probe.json")
        res = self.server.remote("install-practice", {"src": f"{rwork}/{vid}", "practice": PRACTICE, "version": vid,
                                                      "sha256": shas, "probe": f"{rwork}/{vid}.probe.json"},
                                 timeout=600)
        self.say(f"Practice version {vid} installed on the server and made current ({res['probe_rows']} probe rows "
                 f"scored the same there). {PRACTICE_WORDS}.")
        return 0, False

    # ---- clean-up
    def clean_up(self, work=None):
        """--work NAME: that one folder. Without it: every folder of this tool that is at least a day old. Never one
        whose server step still runs (its log and result are written there), and never a younger one: a run may
        still be using it (the daily practice task, or a test run waiting hours for learn / check)."""
        if work is not None and not WORK_RE.match(work):
            raise Refused(f"{work!r} is not one of this tool's work folders (server-lab-<date>-<time>-<kind>)")
        busy = self.server.busy_works()
        if work is not None:
            if work in busy:
                raise Refused(f"the server step of {work} still runs (unit serverlab-{work}-...): nothing was removed; "
                              "run clean-up again after it ends")
            there, here, kept = [work], [work], []
        else:
            names = self.server.remote("work-folders", {"tmp": TMP})["names"]
            local = (sorted(p.name for p in self.work_root.iterdir() if WORK_RE.match(p.name))
                     if self.work_root.is_dir() else [])
            now = self.clock()
            old = lambda n: n not in busy and work_age_s(n, now) >= CLEAN_MIN_AGE_S        # noqa: E731
            there, here = [n for n in names if old(n)], [n for n in local if old(n)]
            kept = sorted(set(names + local) - set(there + here))
        res = self.server.remote("clean", {"tmp": TMP, "names": there})
        removed = []
        for name in here:
            p = self.work_root / name
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p)
                removed.append(name)
        self.say(f"server: removed {len(res['removed'])} temp folder(s) {res['removed']}; laptop: removed "
                 f"{len(removed)} {removed}")
        if kept:
            self.say(f"kept {len(kept)} folder(s) less than a day old or still running (a run may be using them): "
                     f"{kept}")
        return 0


class _Tee:
    def __init__(self, *streams):
        self.streams = streams

    def write(self, s):
        for st in self.streams:
            st.write(s)
        return len(s)

    def flush(self):
        for st in self.streams:
            st.flush()


@contextlib.contextmanager
def _tee(path):
    """Everything printed also goes to `path` (appended, UTF-8): the daily task's log."""
    if not path:
        yield
        return
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"==== {time.strftime('%Y-%m-%d %H:%M:%S')} server_lab {' '.join(sys.argv[1:])}\n")
        old = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = _Tee(old[0], f), _Tee(old[1], f)
        try:
            yield
        finally:
            sys.stdout, sys.stderr = old


def main(argv=None, tool=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["remote"]:
        return remote_main(argv[1:])
    ap = argparse.ArgumentParser(description="Lab work against the Candle server (run on the laptop; never trades).")
    ap.add_argument("--log", help="also append everything printed to this file (the daily task's log)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check-code", help="laptop vs server: clue code + test rules fingerprints")
    t = sub.add_parser("test-run", help="the owner's clean lab test: plan (dry run), --go runs it on the server")
    t.add_argument("--go", action="store_true")
    t.add_argument("--note", help="the owner's decision in their words, written in the lab log and live.json "
                                  "(none given: a plain 'no note given' line with the date)")
    t.add_argument("--resume", metavar="FREEZE", help="finish a lab test whose learn ended but whose check never did "
                                                      "(no new learn): check, result, choose, reports")
    p = sub.add_parser("practice-train", help="PRACTICE model (learning only): build here, --go installs it there")
    p.add_argument("--go", action="store_true")
    c = sub.add_parser("clean-up", help="remove this tool's temp folders here and on the server (those a day old "
                                        "whose server step no longer runs)")
    c.add_argument("--work", help="only this one, whatever its age (server-lab-<date>-<time>-<kind>)")
    a = ap.parse_args(argv)
    with _tee(a.log):
        tool = tool or Tool()
        try:
            if a.cmd == "check-code":
                tool.check_code()
                rc = 0
            elif a.cmd == "test-run":
                rc = tool.test_run(go=a.go, note=a.note, resume=a.resume)
            elif a.cmd == "practice-train":
                rc = tool.practice_train(go=a.go)
            else:
                rc = tool.clean_up(a.work)
        except Refused as e:
            print(f"STOPPED: {e}", flush=True)
            rc = 2
        except ToolError as e:
            print(f"FAILED: {e}", flush=True)
            rc = 1
        except Exception:  # noqa: BLE001 -- the daily log must show what broke
            traceback.print_exc()
            rc = 1
        print(f"(exit {rc})", flush=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
