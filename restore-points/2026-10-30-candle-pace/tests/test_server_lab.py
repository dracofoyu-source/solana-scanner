import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import contextlib
import gzip
import io
import json
import math
import shlex
import shutil
import sqlite3
import tarfile
import tempfile
import time
from pathlib import Path

import joblib
from tests._t import run
from tools import server_lab as sl
from tracker import lab
from tracker.dataset import CLUE_COLUMNS, TRADE_V2_FROM
from tracker.live_tries import LiveTry
from tracker.synth import make_rows, write

DAY = 86400
NOW = 1_792_500_000.0                                    # 20 Oct 2026
ROWS = make_rows(seed=5, days=3, per_day=1000)           # made-up coins (15-18 Oct): small enough for a quick learn


class Clock:
    """The tests' clock: sleeping moves it on at once."""

    def __init__(self):
        self.t = time.time()

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class FakeServer:
    """The server for these tests: its /home/ubuntu is a temp folder, ssh and scp are answered here, and `remote`
    steps run the tool's real server code on that folder. No network, no ssh."""

    def __init__(self, root):
        self.home = Path(root) / "server-home"
        self.data = self.home / "candle" / "solana-scanner" / "data" / "v1"
        self.lab = self.data.parent / "lab"
        self.tmp = self.home / "tmp"
        for k in sl.DAY_KINDS:
            (self.data / k).mkdir(parents=True)
            with gzip.open(self.data / k / "2026-10-18.jsonl.gz", "wt", encoding="utf-8") as f:
                f.write(json.dumps({"mint": "X", "kind": k}) + "\n")
        db = sqlite3.connect(self.data / "tracker.db")
        db.execute("CREATE TABLE coins(mint TEXT, created REAL)")
        db.execute("INSERT INTO coins VALUES('X', 1.0)")
        db.commit()
        db.close()
        self.tmp.mkdir()
        self.calls, self.actions, self.units, self.chosen, self.overrides = [], [], [], [], {}
        self.status = [{"live": {"on": True, "text": "1 idea live", "ideas": 1}}]
        self.unit_state, self.kill_units = "ActiveState=inactive\nResult=success\n", False
        self.unit_list, self.choose_rc, self.fail_get = "", 0, set()

    def path(self, s):
        return s.replace(sl.HOME, self.home.as_posix())

    def __call__(self, argv, cwd=None, stdin=None, timeout=None):
        self.calls.append(list(argv))
        if argv[0] == "scp":
            return self._scp(argv[2 + len(sl.SSH_OPTS):], Path(cwd))
        assert argv[0] == "ssh" and list(argv[1:-2]) == list(sl.SSH_OPTS) and argv[-2] == sl.SERVER, argv
        words = shlex.split(argv[-1])
        if "remote" in words:
            i = words.index("remote")
            action, raw = words[i + 1], words[i + 2]
            if raw.startswith("@"):
                raw = Path(self.path(raw[1:])).read_text(encoding="utf-8")
            if "systemd-run" in words:
                self.units.append(words)
                log = Path(self.path(next(w for w in words if w.startswith("StandardOutput=append:")).split(":", 1)[1]))
                if self.kill_units:
                    log.write_text("Killed\n", encoding="utf-8")
                    return 0, "Running as unit", ""
                rc, out, err = self._remote(action, self.path(raw))
                with open(log, "a", encoding="utf-8") as f:
                    f.write(out + err)
                return 0, "Running as unit", ""
            assert stdin == Path(sl.__file__).read_bytes()          # the tool sends itself to run its server part
            return self._remote(action, self.path(raw))
        if words[:2] == ["systemctl", "show"]:
            return 0, self.unit_state, ""
        if words[:2] == ["systemctl", "list-units"]:
            assert words[-1] == "serverlab-*" and "'serverlab-*'" in argv[-1]     # quoted: the shell never globs it
            return 0, self.unit_list, ""
        if "reset-failed" in words:
            self.actions.append("reset-failed")
            return 0, "", ""
        if words[0] == "curl":
            st = self.status.pop(0) if len(self.status) > 1 else self.status[0]
            return 0, json.dumps(st), ""
        if "tracker.live_tries" in words:
            self.chosen.append(words)
            if self.choose_rc:
                return self.choose_rc, "", "lab.FreezeMismatch: the code on disk changed since the tracker started"
            return 0, "live: H13gb@T10/1%\nstatus: live -- 1 idea(s) live", ""
        raise AssertionError(f"unexpected server command: {argv[-1]}")

    def _remote(self, action, raw):
        self.actions.append(action)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = sl.remote_main([action, raw], actions={**sl.REMOTE_ACTIONS, **self.overrides})
        return rc, out.getvalue(), err.getvalue()

    def _scp(self, args, cwd):
        pre = sl.SERVER + ":"
        rec, (src, dst) = args[0] == "-r", args[-2:]
        if src.startswith(pre):
            s, d = Path(self.path(src[len(pre):])), cwd / dst
        else:
            s, d = cwd / src, Path(self.path(dst[len(pre):]))
        assert "/" not in (dst if src.startswith(pre) else src)    # the laptop side is a bare name in its folder
        if src.startswith(pre) and s.name in self.fail_get:          # a Wi-Fi drop: half a file arrives
            d.write_bytes(b"half")
            return 1, "", "client_loop: send disconnect: Broken pipe"
        if not s.exists():
            return 1, "", f"scp: {s}: No such file or directory"
        if rec:
            shutil.copytree(s, d)
        else:
            shutil.copyfile(s, d)
        return 0, "", ""


def fake_build(data_dir, out, start, end, now=None):
    data_dir = Path(data_dir)
    assert (data_dir / "tracker.db").is_file() and all((data_dir / k).is_dir() for k in sl.DAY_KINDS)
    assert start == 0 and now == end
    write(ROWS, out)
    return {}


def make(root, say=None):
    fake, clock, out = FakeServer(root), Clock(), []
    server = sl.Server(runner=fake, sleep=clock.sleep, clock=clock)
    tool = sl.Tool(server=server, say=say or out.append, clock=clock, sleep=clock.sleep, builder=fake_build,
                   work_root=Path(root) / "laptop", research_dir=Path(root) / "research")
    return tool, fake, out, clock


def add_freeze(fake, fid, b_end, synthetic=False):
    d = fake.lab / fid
    d.mkdir(parents=True)
    (d / "freeze.json").write_text(json.dumps({"cuts": {"learn": [0, 1], "checkA": [1, 2], "checkB": [2, b_end]},
                                               "synthetic": synthetic}), encoding="utf-8")


def mm(alerts=40, runners=5, hit=0.1, pnl=10.0, luck=0.001):
    return {"alerts_raw": alerts, "runners_raw": runners, "hit": hit, "base": 0.02, "pnl_usd": pnl, "luck_p": luck}


def raises(fn, kind=sl.Refused, words=""):
    try:
        fn()
    except kind as e:
        assert words in str(e), str(e)
        return e
    raise AssertionError(f"expected {kind.__name__}")


# ---------------------------------------------------------------- plain helpers
def test_min_days_rounds_down():
    assert sl.min_days_for(3.17) == 3.1 and sl.min_days_for(6.99) == 6.9 and sl.min_days_for(0.1) == 0.1
    assert sl.min_days_for(7.0) is None and sl.min_days_for(12.4) is None
    for span in (0.1, 0.30000000000000004, 1.0, 2.9999999, 3.1, 5.55, 6.95):
        md = sl.min_days_for(span)
        assert md <= span and span - md < 0.1 + 1e-9 and round(md, 1) == md, (span, md)
    raises(lambda: sl.min_days_for(0.05), words="too few")


def test_clean_guard_math():
    fz = [{"id": "a", "cuts": {"checkB": [0, 100.0]}}, {"id": "b", "cuts": {"checkB": [0, 250.0]}},
          {"id": "made-up", "cuts": {"checkB": [0, 9e9]}, "synthetic": True}]
    assert sl.clean_guard(250.0, fz) == (True, 250.0, "b")             # ending right where the old check B ended: ok
    assert sl.clean_guard(249.9, fz) == (False, 250.0, "b")
    assert sl.clean_guard(1.0, []) == (True, None, None)
    assert sl.clean_guard(1.0, fz[2:]) == (True, None, None)          # made-up-coin freezes never count
    # the earliest clean time: a snapshot then puts the new learn end exactly on the old check-B end
    t0, b_end, lag = float(TRADE_V2_FROM), TRADE_V2_FROM + 3.1 * DAY, 28 * 3600.0
    snap = sl.earliest_clean_time(t0, b_end, lag)
    assert math.isclose(snap, t0 + 3.1 * DAY / 0.6 - 1 + lag)
    last = snap - lag                                                  # the last counted launch at that snapshot
    assert math.isclose(t0 + lab.SPLIT[0] * (last + 1 - t0), b_end, abs_tol=1e-3)


def test_plan_on_a_dataset():
    with tempfile.TemporaryDirectory() as d:
        ds = Path(d) / "dataset_all_x.csv.gz"
        write(ROWS, ds)
        c = lab.counted(lab.read_dataset(ds))
        k = lab.cuts(c)
        snap = float(c["created"].max()) + 30 * 3600
        p = sl.make_plan(ds, [], snap)
        assert p["clean"] and p["earliest_clean"] is None and p["latest_freeze"] is None
        assert p["min_days"] == math.floor(lab.span_days(c) * 10) / 10 < lab.MIN_LEARN_DAYS
        assert p["cuts"] == {q: list(v) for q, v in k.items()} and p["coins"] == c["mint"].nunique()
        late = [{"id": "old", "cuts": {"checkB": [0, k["learn"][1] + 3600]}}]
        p2 = sl.make_plan(ds, late, snap)
        assert not p2["clean"] and p2["latest_freeze"] == "old"
        t0 = float(c["created"].min())
        assert math.isclose(p2["earliest_clean"], sl.earliest_clean_time(t0, k["learn"][1] + 3600,
                                                                          snap - float(c["created"].max())))
        assert snap < p2["earliest_clean"] < snap + DAY
        text = "\n".join(sl.plan_lines(p2))
        assert "clean: NO -- not clean yet: earliest clean time about" in text and "lifted to" in text


def test_version_numbering():
    now = time.mktime((2026, 10, 20, 9, 30, 0, 0, 0, -1))
    assert sl.next_version([], now) == (1, "P1-20261020")
    names = ["P1-20261018", "P3-20261019", "P2-20261019", "junk", "P0-20261020", "P7-2026102", "p9-20261020",
             ".P8-20261020.part", "P01-20261020"]
    assert sl.next_version(names, now) == (4, "P4-20261020")
    assert sl.VERSION_RE.match("P12-20261101") and not sl.VERSION_RE.match("P12-20261101x")


def test_libraries_must_match():
    here = {"python": "3.14.6", "numpy": "2.5.2", "pandas": "3.0.5", "scikit-learn": "1.9.1", "scipy": "1.18.1",
            "joblib": "1.6.0"}
    there = dict(here, python="3.14.4")
    assert sl.check_libraries(here, there) == there      # Python's patch version may differ: the server's go in
    for lib in sl.SAME_LIBS:
        raises(lambda: sl.check_libraries(here, dict(there, **{lib: "0.0"})), words=lib)
    raises(lambda: sl.check_libraries(here, {}), words="nothing was trained")


def test_nearest_misses():
    summary = [{"try": "P", "verdict": "pass", "checkA": mm(), "checkB": mm()},
               {"try": "far", "verdict": "fail", "checkA": mm(alerts=3, pnl=-80), "checkB": mm(alerts=2, pnl=-50)},
               {"try": "near", "verdict": "fail", "checkA": mm(pnl=-5), "checkB": mm()},
               {"try": "not carried", "verdict": "not carried to check B", "checkA": mm(), "checkB": None},
               {"try": "near2", "verdict": "could be luck", "checkA": mm(pnl=-1), "checkB": mm(luck=0.2, pnl=99)}]
    assert [s["try"] for s in sl.nearest_misses(summary)] == ["near", "near2", "far"]


def test_manifest_shape():
    with tempfile.TemporaryDirectory() as d:
        ds = Path(d) / "dataset_all_x.csv.gz"
        write(ROWS, ds)
        versions = dict(lab.library_versions(), python="3.14.4")
        man = sl.train_practice(ds, Path(d), "P3-20261020", 3, versions, NOW)
        assert list(man) == ["version", "n", "trained_at", "trained_through", "rows", "coins", "runners", "versions",
                             "note", "tries"]
        assert man["version"] == "P3-20261020" and man["n"] == 3 and man["trained_at"] == NOW
        assert man["versions"] == versions and "PRACTICE" in man["note"] and "not a buy signal" in man["note"]
        assert "same coins it learned from" in man["note"] and "not a hit rate" in man["note"]   # in-sample numbers
        c = lab.counted(lab.read_dataset(ds))
        g = lab.group(c[c["moment"] == 10], "trade")
        seen = lab._model_rows(g)
        assert man["trained_through"] == float(seen["created"].max()) and man["rows"] == len(seen)
        assert man["coins"] == seen["mint"].nunique()
        assert man["runners"] == seen.loc[seen["runner"] == 1, "mint"].nunique()
        assert man["runners"] > 0
        vdir = Path(d) / "P3-20261020"
        assert sorted(p.name for p in vdir.iterdir()) == ["manifest.json", "model_T10_gb.joblib", "model_T10_lr.joblib"]
        assert json.loads((vdir / "manifest.json").read_text(encoding="utf-8")) == man
        assert [t["try"] for t in man["tries"]] == ["P3-20261020:H13gb@T10/1%", "P3-20261020:H13lr@T10/1%"]
        for t in man["tries"]:
            name = t["idea"]["id"][3:]
            assert list(t) == ["try", "idea", "moment", "cutoff", "threshold", "learn_rows", "learn"]
            assert t["learn_rows"] == "training (in-sample)"         # like the lab's own "held-out" / "all"
            assert t["idea"] == {"id": f"H13{name}", "clue": f"score_{name}", "kind": "high", "group": "trade"}
            assert t["moment"] == 10 and t["cutoff"] == 1 and isinstance(t["threshold"], float)
            assert list(t["learn"]) == ["base", "alerts", "runners"] and math.isclose(t["learn"]["base"],
                                                                                      lab.base_rate(g))
            lt = LiveTry(t, model=joblib.load(vdir / f"model_T10_{name}.joblib"))     # the tracker's reader takes it
            assert lt.model_name == name and lt.threshold == t["threshold"] and lt.needs_trades()
            scores = lab.model_scores(lt.model, g)
            fired = scores >= lt.threshold
            share = g.loc[fired, "meta_weight"].sum() / g.loc[scores.notna(), "meta_weight"].sum()
            assert 0.01 <= share < 0.1 and int(fired.sum()) == t["learn"]["alerts"]
            assert int((g.loc[fired, "runner"] == 1).sum()) == t["learn"]["runners"]
        probe = json.loads((Path(d) / "P3-20261020.probe.json").read_text(encoding="utf-8"))
        assert probe["columns"] == list(CLUE_COLUMNS) and len(probe["rows"]) == min(sl.PROBE_ROWS, len(seen))
        assert set(probe["scores"]) == {"gb", "lr"} and len(probe["scores"]["gb"]) == len(probe["rows"])


# ---------------------------------------------------------------- the server's part
def test_server_copy_is_a_real_snapshot():
    with tempfile.TemporaryDirectory() as d:
        fake = FakeServer(d)
        raises(lambda: sl.r_snapshot({"data": str(fake.data), "work": str(fake.tmp / "not-mine")}),
               words="work folders")
        work = fake.tmp / "server-lab-20261020-101010-test"
        res = sl.r_snapshot({"data": str(fake.data), "work": str(work)})
        assert res["sha256"] == sl._sha256(res["tar"]) and res["bytes"] == Path(res["tar"]).stat().st_size
        assert sorted(p.name for p in work.iterdir()) == ["SNAPSHOT_TS", "snap.tar"]     # the db copy is in the tar
        with tarfile.open(res["tar"]) as tf:
            names = set(tf.getnames())
            tf.extractall(Path(d) / "x", filter="data")
        assert {"SNAPSHOT_TS", "v1/tracker.db"} | {f"v1/{k}/2026-10-18.jsonl.gz" for k in sl.DAY_KINDS} <= names
        db = sqlite3.connect(Path(d) / "x" / "v1" / "tracker.db")
        assert db.execute("SELECT mint FROM coins").fetchall() == [("X",)]
        db.close()
        assert float((Path(d) / "x" / "SNAPSHOT_TS").read_text(encoding="utf-8")) == res["snapshot_ts"]
        sl.r_remove_file({"path": res["tar"]})
        assert not Path(res["tar"]).exists()
        raises(lambda: sl.r_remove_file({"path": str(fake.data / "tracker.db")}), words="work folders")
        assert (fake.data / "tracker.db").exists()


def test_install_refuses_what_the_server_cant_trust():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        ds = root / "dataset_all_x.csv.gz"
        write(ROWS, ds)
        work = root / "tmp" / "server-lab-20261020-101010-practice"
        work.mkdir(parents=True)
        vid = "P2-20261020"
        sl.train_practice(ds, work, vid, 2, lab.library_versions(), NOW)
        practice = root / "practice"
        (practice / "P1-20261019").mkdir(parents=True)
        shas = {p.name: sl._sha256(p) for p in (work / vid).iterdir()}
        args = {"src": str(work / vid), "practice": str(practice), "version": vid, "sha256": shas,
                "probe": str(work / f"{vid}.probe.json")}
        install = lambda **kw: (lambda: sl.r_install_practice({**args, **kw}))       # noqa: E731
        raises(install(sha256={**shas, "manifest.json": "0" * 64}), sl.ToolError, "didn't arrive intact")
        raises(install(sha256={k: v for k, v in shas.items() if k != "model_T10_lr.joblib"}), words="exactly")
        raises(install(src=str(root / vid)), words="work folders")
        probe = json.loads(Path(args["probe"]).read_text(encoding="utf-8"))
        (work / "bad.probe.json").write_text(json.dumps(dict(probe, scores={**probe["scores"], "gb": [
            s + 0.01 for s in probe["scores"]["gb"]]})), encoding="utf-8")
        raises(install(probe=str(work / "bad.probe.json")), words="scores the gb model differently")
        (practice / "P5-20261019").mkdir()
        raises(install(), words="appeared on the server meanwhile")
        shutil.rmtree(practice / "P5-20261019")
        mpath = work / vid / "manifest.json"
        good = mpath.read_text(encoding="utf-8")
        man = json.loads(good)
        man["versions"]["scikit-learn"] = "0.1"
        mpath.write_text(json.dumps(man), encoding="utf-8")
        raises(install(sha256={**shas, "manifest.json": sl._sha256(mpath)}), words="not the server's")
        mpath.write_text(good, encoding="utf-8")
        assert not (practice / vid).exists() and not (practice / "current.json").exists()
        res = sl.r_install_practice(args)
        assert res["probe_rows"] == len(probe["rows"]) and (practice / vid / "model_T10_gb.joblib").is_file()
        assert json.loads((practice / "current.json").read_text(encoding="utf-8"))["version"] == vid
        assert sorted(p.name for p in practice.iterdir()) == ["P1-20261019", vid, "current.json"]   # no temp files


# ---------------------------------------------------------------- the commands (fake server)
def test_code_mismatch_stops_everything():
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, _ = make(d)
        real = sl.r_fingerprints
        fake.overrides["fingerprints"] = lambda a: {**real(a), "clue": "0" * 64}
        for go in (False, True):
            raises(lambda: tool.test_run(go=go), words="clue code")
            raises(lambda: tool.practice_train(go=go), words="nothing was done")
        fake.overrides["fingerprints"] = lambda a: {**real(a), "rules": "1" * 64}
        raises(tool.check_code, words="test rules")
        assert set(fake.actions) == {"fingerprints"} and not fake.units
        assert "DIFFERENT" in "\n".join(out)


def test_library_mismatch_refuses_practice():
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, _ = make(d)
        real = sl.r_fingerprints
        fake.overrides["fingerprints"] = lambda a: {**real(a), "versions": {**real(a)["versions"],
                                                                             "scikit-learn": "1.8.0"}}
        raises(lambda: tool.practice_train(go=True), words="scikit-learn")
        assert fake.actions == ["fingerprints"] and not (Path(d) / "laptop").exists()


def test_practice_waits_while_a_lab_step_runs():
    # the daily 7:30 retrain must not copy the server's data while a lab test's learn / check runs there (2 CPUs,
    # ~2 GB free): it stops (exit 2 in the log) and tomorrow's run trains as usual
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, _ = make(d)
        running = "server-lab-20261027-060000-test"
        fake.unit_list = f"serverlab-{running}-check.service loaded active running /home/ubuntu/venv/bin/python -u\n"
        for go in (False, True):
            raises(lambda: tool.practice_train(go=go), words=f"still runs on the server ({running})")
        assert fake.actions == ["fingerprints"] * 2 and not fake.units
        assert not (fake.lab / "practice").exists() and not (Path(d) / "laptop").exists()
        fake.unit_list = f"● serverlab-{running}-check.service loaded failed failed /home/ubuntu/venv/bin/python\n"
        assert tool.practice_train(go=False) == 0                           # ended (even failed): it trains again


def test_test_run_dry_run_changes_nothing():
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, _ = make(d)
        real_run = sl.subprocess.run

        def boom(*a, **kw):
            raise AssertionError("a command ran without the runner")
        sl.subprocess.run = boom
        try:
            assert tool.test_run(go=False) == 0
        finally:
            sl.subprocess.run = real_run
        assert fake.actions == ["fingerprints", "snapshot", "remove-file", "freezes", "clean"]
        assert not fake.units and not fake.lab.exists() and not fake.chosen
        text = "\n".join(out)
        assert "clean: YES" in text and "Dry run" in text and "lifted to" in text and "same" in text
        assert list(fake.tmp.iterdir()) == [] and list((Path(d) / "laptop").iterdir()) == []


def test_not_clean_stops_before_anything_is_learned():
    k = lab.cuts(lab.counted(ROWS))
    for go in (False, True):
        with tempfile.TemporaryDirectory() as d:
            tool, fake, out, _ = make(d)
            add_freeze(fake, "20261019-212358-5dd3", k["learn"][1] + 2 * 3600)
            add_freeze(fake, "made-up", 9e9, synthetic=True)
            e = raises(lambda: tool.test_run(go=go))
            assert str(e).startswith("not clean yet: earliest clean time about")
            assert "accept-dataset" not in fake.actions and not fake.units and fake.actions[-1] == "clean"
            text = "\n".join(out)
            assert "clean: NO" in text and "made-up-coin test freeze(s) ignored" in text
            assert list(fake.tmp.iterdir()) == [] and list((Path(d) / "laptop").iterdir()) == []


def test_test_run_go_learns_and_checks_on_the_server():
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, clock = make(d)
        add_freeze(fake, "20261001-000000-aaaa", float(TRADE_V2_FROM))   # an old run whose checks ended earlier
        assert tool.test_run(go=True, note="owner test note") == 0
        assert fake.actions[:5] == ["fingerprints", "snapshot", "remove-file", "freezes", "accept-dataset"]
        assert [u[u.index("remote") + 1] for u in fake.units] == ["learn", "check"]
        unit = fake.units[0]
        assert unit[:3] == ["sudo", "-n", "systemd-run"] and "--uid=ubuntu" in unit and "--gid=ubuntu" in unit
        for need in ("MemoryMax=1400M", "MemorySwapMax=1500M", "CPUWeight=20", "Nice=15", f"WorkingDirectory={sl.REPO}",
                     "OMP_NUM_THREADS=1", f"HOME={sl.HOME}", f"TMPDIR={sl.TMP}", sl.PY):
            assert need in unit, need
        fids = [p.name for p in fake.lab.iterdir() if (p / "freeze.json").exists() and p.name != "20261001-000000-aaaa"]
        assert len(fids) == 1
        events = [json.loads(x) for x in (fake.lab / "lab_log.jsonl").read_text(encoding="utf-8").splitlines()]
        assert [e["event"] for e in events] == ["note", "learn", "check"] and "owner test note" in events[0]["text"]
        assert events[0]["text"].startswith("owner test note: this learn runs with the days so far")
        assert "minimum lifted from 7 to" in events[0]["text"] and lab.MIN_LEARN_DAYS == 7      # back to normal
        fr = json.loads((fake.lab / fids[0] / "freeze.json").read_text(encoding="utf-8"))
        assert Path(fr["dataset_path"]).parent == fake.lab and fr["synthetic"] is False
        day = time.strftime("%Y-%m-%d", time.localtime(clock()))
        research = Path(d) / "research"
        assert sorted(p.name for p in research.iterdir()) == [f"lab-run-{day}-learn.md", f"lab-run-{day}-report.md"]
        assert (research / f"lab-run-{day}-report.md").read_bytes() == (fake.lab / fids[0] / "report.md").read_bytes()
        passed = bool(events[-1]["passed"])
        assert bool(fake.chosen) == passed
        text = "\n".join(out)
        assert f"Lab test {fids[0]}" in text and "Reports saved here (not committed)" in text
        assert passed or "Nothing passed in this test; the live ideas (if any) are unchanged" in text
        assert list(fake.tmp.iterdir()) == [] and list((Path(d) / "laptop").iterdir()) == []


def passing_lab(fake, check_report=True):
    """learn + check on the fake server: freeze F1, where H13gb passes (two near misses)."""
    def learn(a):
        (fake.lab / "F1").mkdir(parents=True)
        (fake.lab / "F1" / "learn_report.md").write_text("learn", encoding="utf-8")
        return {"freeze": "F1", "cuts": {"learn": [0, 1]}, "counted_days": 3.0}

    def check(a):
        if check_report:
            (fake.lab / "F1" / "report.md").write_text("report", encoding="utf-8")
        summary = [{"try": "H13gb@T10/1%", "verdict": "pass", "checkA": mm(), "checkB": mm()},
                   {"try": "H3@T10/1%", "verdict": "too few alerts", "checkA": mm(alerts=3),
                    "checkB": mm(alerts=2, pnl=-50)},
                   {"try": "H5@T10/1%", "verdict": "fail", "checkA": mm(pnl=-5), "checkB": mm()}]
        return {"freeze": "F1", "passed": ["H13gb@T10/1%"], "report": "", "checked_before": 1, "summary": summary}
    fake.overrides.update(learn=learn, check=check)


def test_passed_tries_become_live():
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, clock = make(d)
        (Path(d) / "research").mkdir()
        day = time.strftime("%Y-%m-%d", time.localtime(clock()))
        (Path(d) / "research" / f"lab-run-{day}-report.md").write_text("an earlier run today", encoding="utf-8")
        passing_lab(fake)
        fake.status = [{}, {"live": {"on": True, "text": "starting", "ideas": 0}},
                       {"live": {"on": True, "text": "1 idea live", "ideas": 1}}]
        note = "owner: 'Yes, make it live' ($50 test)"
        assert tool.test_run(go=True, note=note) == 0
        assert len(fake.chosen) == 1
        w = fake.chosen[0]
        assert w[w.index("--freeze") + 1] == "F1" and w[w.index("--tries") + 1] == "all"
        assert w[w.index("--note") + 1] == note
        assert len([c for c in fake.calls if c[-1].startswith("curl")]) == 3
        text = "\n".join(out)
        assert "The tracker shows 1 live idea(s)" in text and "Passed (now chosen as live ideas): H13gb@T10/1%" in text
        assert text.index("H5@T10/1%") < text.index("H3@T10/1%")              # the nearest miss first
        assert (Path(d) / "research" / f"lab-run-{day}-report-2.md").read_text(encoding="utf-8") == "report"
        assert (Path(d) / "research" / f"lab-run-{day}-report.md").read_text(encoding="utf-8") == "an earlier run today"


def test_a_failed_report_download_never_stops_choose():
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, clock = make(d)
        passing_lab(fake, check_report=False)            # report.md can't be downloaded (as after a Wi-Fi drop)
        assert tool.test_run(go=True, note="owner: 'Yes'") == 0
        assert len(fake.chosen) == 1                     # the passing try was still made live
        text = "\n".join(out)
        assert text.index("Lab test F1: 1 of 3 tries passed") < text.index("live: H13gb@T10/1%")   # result first
        assert "Nearest misses:" in text and "Passed (now chosen as live ideas): H13gb@T10/1%" in text
        assert "WARNING: couldn't download report.md" in text
        assert f"These reports stay on the server (copy them later): {sl.LAB}/F1/report.md" in text
        day = time.strftime("%Y-%m-%d", time.localtime(clock()))
        assert sorted(p.name for p in (Path(d) / "research").iterdir()) == [f"lab-run-{day}-learn.md"]  # no half file
        assert list(fake.tmp.iterdir()) == [] and list((Path(d) / "laptop").iterdir()) == []


def test_a_failed_choose_still_shows_the_result_and_the_command():
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, clock = make(d)
        clock.t = time.mktime((2026, 10, 22, 12, 0, 0, 0, 0, -1))
        passing_lab(fake)
        fake.choose_rc = 1
        e = raises(lambda: tool.test_run(go=True), sl.ToolError, "they were NOT made live")
        note = "no note given (tools/server_lab.py test-run --go, Thu 22 Oct 2026)"
        assert sl.choose_command("F1", note) in str(e)
        w = fake.chosen[0]
        assert w[w.index("--note") + 1] == note == sl.default_note(clock()) and "owner" not in note
        text = "\n".join(out)
        assert "Lab test F1: 1 of 3 tries passed" in text and "Nearest misses:" in text
        assert "Making them live ideas FAILED" in text and "Run this on the server by hand" in text
        assert "Passed (now chosen" not in text and "Reports saved here" in text
        assert len(list((Path(d) / "research").iterdir())) == 2
        kept = next(fake.tmp.iterdir())                  # the failed run's small files stay for a look
        assert json.loads((kept / "learn.args.json").read_text(encoding="utf-8"))["note"] == note   # learn's note too


def test_a_failure_removes_the_big_copies():
    def leftovers(root):
        return sorted(p.relative_to(root).as_posix() for p in Path(root).rglob("*"))
    # the download breaks off twice: the server's tar and the laptop's half file both go; the small files stay
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, _ = make(d)
        fake.fail_get = {"snap.tar"}
        raises(lambda: tool.test_run(go=False), sl.ToolError, "downloading")
        work = next(fake.tmp.iterdir()).name
        assert "tidy" in fake.actions and leftovers(fake.tmp) == [work, f"{work}/SNAPSHOT_TS"]
        assert leftovers(Path(d) / "laptop") == [work]
        assert "Kept the small temp files" in out[-1]
    # the copy arrives changed: the same
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, _ = make(d)
        fake.overrides["snapshot"] = lambda a: {**sl.r_snapshot(a), "sha256": "0" * 64}
        raises(lambda: tool.practice_train(go=True), sl.ToolError, "sha256 differs")
        work = next(fake.tmp.iterdir()).name
        assert leftovers(fake.tmp) == [work, f"{work}/SNAPSHOT_TS"] and leftovers(Path(d) / "laptop") == [work]
    # the dataset build crashes: the unpacked copy (the whole database) goes
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, _ = make(d)

        def crash(*a, **kw):
            raise MemoryError("build ran out of memory")
        tool.builder = crash
        raises(lambda: tool.practice_train(go=True), MemoryError)
        work = next(fake.tmp.iterdir()).name
        assert leftovers(fake.tmp) == [work, f"{work}/SNAPSHOT_TS"] and leftovers(Path(d) / "laptop") == [work]
    # on the server only the big copies go, and only in this tool's own folders
    with tempfile.TemporaryDirectory() as d:
        w = Path(d) / "server-lab-20261020-101010-test"
        w.mkdir()
        for n in ("snap.tar", "snap.tar.part", "tracker.db", "tracker.db-journal", "dataset_all_2026-10-20_1010.csv.gz",
                  "learn.log", "learn.args.json", "learn.result.json", "server_lab.py"):
            (w / n).write_text("x", encoding="utf-8")
        assert sorted(sl.r_tidy({"work": str(w)})["removed"]) == ["dataset_all_2026-10-20_1010.csv.gz", "snap.tar",
                                                                  "snap.tar.part", "tracker.db", "tracker.db-journal"]
        assert sorted(p.name for p in w.iterdir()) == ["learn.args.json", "learn.log", "learn.result.json",
                                                       "server_lab.py"]
        raises(lambda: sl.r_tidy({"work": d}), words="work folders")


def test_reading_a_unit_result_twice_changes_nothing():
    with tempfile.TemporaryDirectory() as d:
        w = Path(d) / "server-lab-20261020-101010-test"
        w.mkdir()
        (w / "check.result.json").write_text(json.dumps({"freeze": "F1"}), encoding="utf-8")
        (w / "check.log").write_text("checking\n", encoding="utf-8")
        args = json.dumps({"path": str(w / "check.result.json"), "log": str(w / "check.log")})
        answers = []
        for _ in range(2):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                assert sl.remote_main(["result", args]) == 0
            answers.append(sl._marked(buf.getvalue()))
        assert answers[0] == answers[1] == {"result": {"freeze": "F1"}, "log_tail": ["checking"]}
        assert json.loads((w / "check.result.json").read_text(encoding="utf-8")) == {"freeze": "F1"}


def log_events(fake, *events):
    fake.lab.mkdir(parents=True, exist_ok=True)
    with open(fake.lab / "lab_log.jsonl", "a", encoding="utf-8") as f:
        for event, fid in events:
            f.write(json.dumps({"time": 1.0, "event": event, "freeze": fid}) + "\n")


def test_a_failed_check_can_be_finished_with_resume():
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, clock = make(d)
        clock.t = time.mktime((2026, 10, 22, 12, 0, 0, 0, 0, -1))

        def check_oom(a):
            raise MemoryError("check ran out of memory")
        fake.overrides["check"] = check_oom
        e = raises(lambda: tool.test_run(go=True, note="owner: 'run it'"), sl.ToolError, "'check' failed on the server")
        fid = next(p.name for p in fake.lab.iterdir() if (p / "freeze.json").exists())
        assert sl.FREEZE_RE.match(fid) and sl.resume_command(fid) in str(e) and "only its check failed" in str(e)
        events = [json.loads(x) for x in (fake.lab / "lab_log.jsonl").read_text(encoding="utf-8").splitlines()]
        assert [x["event"] for x in events] == ["note", "learn"]               # no check was logged
        failed_work = sorted(p.name for p in fake.tmp.iterdir())
        assert len(failed_work) == 1
        raises(lambda: tool.test_run(go=False), words="not clean yet")       # the reviewer's case: a new run waits
        del fake.overrides["check"]
        out.clear()
        units = len(fake.units)
        assert tool.test_run(resume=fid) == 0                                 # dry run: looks, runs nothing
        assert len(fake.units) == units and "new-work" not in fake.actions
        text = "\n".join(out)
        assert f"Lab freeze {fid}: its learn ended, its check never did." in text and "check B:" in text
        assert "Dry run: nothing was checked" in text
        out.clear()
        assert tool.test_run(go=True, resume=fid) == 0                       # the real check on the same freeze
        assert [u[u.index("remote") + 1] for u in fake.units[units:]] == ["check"]
        assert "MemoryMax=1400M" in fake.units[-1] and "snapshot" not in fake.actions[fake.actions.index("new-work"):]
        events = [json.loads(x) for x in (fake.lab / "lab_log.jsonl").read_text(encoding="utf-8").splitlines()]
        assert [x["event"] for x in events] == ["note", "learn", "check"] and events[-1]["freeze"] == fid
        assert len([p for p in fake.lab.iterdir() if (p / "freeze.json").exists()]) == 1       # nothing learned again
        text = "\n".join(out)
        assert f"Lab test {fid}:" in text and "Reports saved here (not committed)" in text
        passed = bool(events[-1]["passed"])
        assert bool(fake.chosen) == passed
        if passed:
            w = fake.chosen[0]
            assert w[w.index("--note") + 1] == sl.default_note(clock(), "test-run --resume")
        assert sorted(p.name for p in fake.tmp.iterdir()) == failed_work      # the resume's own folder is gone
        assert sorted(p.name for p in (Path(d) / "laptop").iterdir()) == failed_work
        raises(lambda: tool.test_run(go=True, resume=fid), words="already checked")    # never twice


def test_resume_refuses_what_it_must_not_finish():
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, clock = make(d)
        for bad in ("../x", "F1", "20261020-101010-ABCD", "20261020-101010-abcd/.."):
            raises(lambda: tool.test_run(go=True, resume=bad), words="not a lab freeze name")
        assert fake.actions == []                                             # refused before any server call
        quiet = io.StringIO()
        with contextlib.redirect_stdout(quiet):
            assert sl.main(["test-run", "--resume", "../x", "--go"], tool=tool) == 2
        assert "STOPPED: '../x' is not a lab freeze name" in quiet.getvalue()
        raises(lambda: tool.test_run(go=True, resume="20261020-101010-abcd"), words="there is no lab freeze")
        raises(lambda: sl.r_freeze_state({"lab": str(fake.lab), "freeze": "../../etc"}), words="not a lab freeze")
        a, b, c, made_up = "20261020-101010-aaaa", "20261021-101010-bbbb", "20261022-101010-cccc", "20261023-0000-x"
        add_freeze(fake, a, 10.0)
        raises(lambda: tool.test_run(go=True, resume=a), words="its learn never ended")
        log_events(fake, ("learn", a), ("check", a))
        raises(lambda: tool.test_run(go=True, resume=a), words="already checked")
        add_freeze(fake, "20261020-111111-dddd", 10.0, synthetic=True)
        log_events(fake, ("learn", "20261020-111111-dddd"))
        raises(lambda: tool.test_run(go=True, resume="20261020-111111-dddd"), words="made-up coins")
        for f in (b, c):
            add_freeze(fake, f, 10.0)
            log_events(fake, ("learn", f))
        add_freeze(fake, made_up, 10.0, synthetic=True)                     # made-up freezes never count as newer
        raises(lambda: tool.test_run(go=True, resume=b), words=f"newer lab freezes are on the server ({c})")
        fake.unit_list = "serverlab-server-lab-20261022-090000-test-check.service loaded active running python\n"
        raises(lambda: tool.test_run(go=True, resume=c), words="still runs on the server")
        assert not fake.units and "new-work" not in fake.actions and list(fake.tmp.iterdir()) == []
        fake.unit_list = ""
        assert tool.test_run(go=False, resume=c) == 0 and not fake.units      # the newest, learned, unchecked: ok


def test_lost_server_messages_say_what_to_do():
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, _ = make(d)
        passing_lab(fake)
        real = tool.server.run_unit

        def lost(step, *a, **kw):
            if step == "check":
                raise sl.StillRunning("lost the server while 'check' runs there (it keeps going; log x)")
            return real(step, *a, **kw)
        tool.server.run_unit = lost
        e = raises(lambda: tool.test_run(go=True, note="owner: 'go'"), sl.StillRunning, "keeps going on the server")
        assert sl.choose_command("F1", "owner: 'go'") in str(e) and sl.resume_command("F1") in str(e)
        assert "NOT live yet" in str(e) and not fake.chosen
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, _ = make(d)

        def lost_learn(step, *a, **kw):
            raise sl.StillRunning("lost the server while 'learn' runs there (it keeps going; log x)")
        tool.server.run_unit = lost_learn
        e = raises(lambda: tool.test_run(go=True), sl.StillRunning, "learn.result.json")
        assert "--resume <that freeze id> --go" in str(e)


def test_live_wait_gives_up_after_8_minutes():
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, clock = make(d)
        fake.status = [{"live": {"on": True, "text": "nothing live", "ideas": 0}}]
        t0 = clock()
        assert tool.make_live("F1", "note") is False
        assert clock() - t0 >= sl.LIVE_WAIT_S and "still shows no live ideas" in out[-1]
        assert len([c for c in fake.calls if c[-1].startswith("curl")]) == sl.LIVE_WAIT_S // sl.LIVE_POLL_S + 1


def test_a_failed_server_step_reports_its_log():
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, _ = make(d)

        def learn(a):
            print("loading 57,945 coins")
            raise MemoryError("out of memory")
        fake.overrides["learn"] = learn
        e = raises(lambda: tool.test_run(go=True), sl.ToolError, "'learn' failed on the server: MemoryError: out of")
        assert not isinstance(e, sl.Refused) and "loading 57,945 coins" in str(e)
        assert [p.name[-4:] for p in fake.tmp.iterdir()] == ["test"] and "Kept the small temp files" in out[-1]
        kept = next(fake.tmp.iterdir())
        assert {"learn.log", "learn.args.json", "learn.result.json"} <= {p.name for p in kept.iterdir()}
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, _ = make(d)
        fake.kill_units, fake.unit_state = True, "ActiveState=failed\nResult=oom-kill\n"
        raises(lambda: tool.test_run(go=True), sl.ToolError, "stopped without an answer (oom-kill")
        assert "reset-failed" in fake.actions and "check" not in fake.actions


def test_practice_dry_run_builds_here_only():
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, clock = make(d)
        assert tool.practice_train(go=False) == 0
        assert fake.actions == ["fingerprints", "practice-versions", "snapshot", "remove-file", "clean"]
        assert not [c for c in fake.calls if c[0] == "scp" and c[-1].startswith(sl.SERVER)]      # nothing uploaded
        assert not (fake.lab / "practice").exists()
        vid = f"P1-{time.strftime('%Y%m%d', time.localtime(clock()))}"
        kept = list((Path(d) / "laptop").iterdir())
        assert len(kept) == 1 and (kept[0] / vid / "manifest.json").is_file()
        text = "\n".join(out)
        assert f'"version": "{vid}"' in text and "Dry run" in text and "not a buy signal" in text


def test_practice_go_installs_the_next_version():
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, clock = make(d)
        practice = fake.lab / "practice"
        for v in ("P1-20261018", "P2-20261019"):
            (practice / v).mkdir(parents=True)
        (practice / "current.json").write_text(json.dumps({"version": "P2-20261019", "set_at": 1.0}), encoding="utf-8")
        assert tool.practice_train(go=True) == 0
        vid = f"P3-{time.strftime('%Y%m%d', time.localtime(clock()))}"
        assert sorted(p.name for p in practice.iterdir()) == ["P1-20261018", "P2-20261019", vid, "current.json"]
        cur = json.loads((practice / "current.json").read_text(encoding="utf-8"))
        assert list(cur) == ["version", "set_at"] and cur["version"] == vid and cur["set_at"] > 1
        man = json.loads((practice / vid / "manifest.json").read_text(encoding="utf-8"))
        assert man["versions"] == lab.library_versions() and man["n"] == 3 and len(man["tries"]) == 2
        assert sorted(p.name for p in (practice / vid).iterdir()) == ["manifest.json", "model_T10_gb.joblib",
                                                                      "model_T10_lr.joblib"]
        assert "made current" in "\n".join(out)
        assert list(fake.tmp.iterdir()) == [] and list((Path(d) / "laptop").iterdir()) == []


def test_clean_up_removes_only_its_own_folders():
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, clock = make(d)
        clock.t = time.mktime((2026, 10, 25, 12, 0, 0, 0, 0, -1))           # both of "mine" are days old
        mine = ["server-lab-20261020-101010-test", "server-lab-20261021-090000-practice"]
        others = ["candle-backup", "server-lab-20261020-101010-other", "server-lab-20261020-101010-test.old",
                  "server-lab-x"]
        for n in mine + others:
            (fake.tmp / n).mkdir()
            (fake.tmp / n / "f").write_text("x", encoding="utf-8")
        laptop = Path(d) / "laptop"
        for n in (mine[0], others[0]):
            (laptop / n).mkdir(parents=True)
        raises(lambda: tool.clean_up("../etc"), words="not one of this tool's work folders")
        assert tool.clean_up(mine[1]) == 0
        assert sorted(p.name for p in fake.tmp.iterdir()) == sorted([mine[0]] + others)
        assert tool.clean_up() == 0
        assert sorted(p.name for p in fake.tmp.iterdir()) == others
        assert sorted(p.name for p in laptop.iterdir()) == [others[0]]
        raises(lambda: sl.r_clean({"tmp": str(fake.tmp), "names": ["candle-backup"]}), words="not one of")
        raises(lambda: sl.r_clean({"tmp": str(fake.tmp), "names": None}), words="exact folder names")
        assert (fake.tmp / "candle-backup" / "f").exists()


def test_clean_up_skips_young_and_running_folders():
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, clock = make(d)
        clock.t = time.mktime((2026, 10, 21, 12, 0, 0, 0, 0, -1))
        done = "server-lab-20261019-090000-test"            # 2 days old, its units ended: goes
        running = "server-lab-20261019-100000-test"         # 2 days old, but its learn still runs there: stays
        young = "server-lab-20261021-090000-practice"       # 3 hours old: the daily practice may still use it
        odd = "server-lab-20261399-000000-test"             # a date that can't be read counts as old
        for n in (done, running, young, odd):
            (fake.tmp / n).mkdir()
            (fake.tmp / n / "learn.log").write_text("x", encoding="utf-8")
        laptop = Path(d) / "laptop"
        for n in (done, running, young):
            (laptop / n).mkdir(parents=True)
        fake.unit_list = (f"serverlab-{running}-learn.service loaded active running /home/ubuntu/venv/bin/python -u\n"
                          f"● serverlab-{done}-check.service loaded failed failed /home/ubuntu/venv/bin/python\n"
                          "candle-tracker.service loaded active running Candle tracker\n")
        assert tool.server.busy_works() == {running}
        assert tool.clean_up() == 0
        assert sorted(p.name for p in fake.tmp.iterdir()) == sorted([running, young])
        assert sorted(p.name for p in laptop.iterdir()) == sorted([running, young])
        assert "kept 2 folder(s) less than a day old or still running" in out[-1]
        raises(lambda: tool.clean_up(running), words="still runs")           # not even by name while it runs
        assert (fake.tmp / running / "learn.log").exists()
        assert tool.clean_up(young) == 0                                     # by name: whatever its age
        assert sorted(p.name for p in fake.tmp.iterdir()) == [running] and not (laptop / young).exists()
        assert sl.work_age_s(young, clock()) == 3 * 3600 and sl.work_age_s(odd, clock()) == math.inf


def test_main_logs_and_exit_codes():
    with tempfile.TemporaryDirectory() as d:
        tool, fake, out, _ = make(d, say=print)
        log = Path(d) / "data" / "practice_daily.log"
        quiet = io.StringIO()
        with contextlib.redirect_stdout(quiet):
            assert sl.main(["--log", str(log), "check-code"], tool=tool) == 0
            k = lab.cuts(lab.counted(ROWS))
            add_freeze(fake, "old", k["learn"][1] + 3600)
            assert sl.main(["--log", str(log), "test-run"], tool=tool) == 2
            fake.overrides["fingerprints"] = lambda a: 1 / 0
            assert sl.main(["--log", str(log), "check-code"], tool=tool) == 1
        text = log.read_text(encoding="utf-8")
        assert text.count("==== ") == 3 and "-> same" in text and "STOPPED: not clean yet" in text
        assert "FAILED: server step 'fingerprints': ZeroDivisionError" in text
        assert [x for x in text.splitlines() if x.startswith("(exit")] == ["(exit 0)", "(exit 2)", "(exit 1)"]


run(globals())
