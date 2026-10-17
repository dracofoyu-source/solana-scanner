"""Stage 3 step 10 rehearsal: made-up "DEMO" ideas run on a COPY of real recorded coins, end to end through the real
live code (Store events -> LiveRunner -> AlertBook), the real grader (the tracker's saved candles) and, served by
serve.py, the real API -> the Candle Radar tab and the extension pop-up. So the owner can see alert cards working
before any real idea is live. Read-only on data/v1 (an sqlite backup + file copies), no network, never data/lab.

usage: rehearsal.py REPO OUT START_UTC HOURS        e.g. rehearsal.py <solana-scanner> <out> 2026-10-16T00:00 5
"""
import json
import shutil
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

repo, out = Path(sys.argv[1]), Path(sys.argv[2])
start = datetime.fromisoformat(sys.argv[3]).replace(tzinfo=timezone.utc).timestamp()
hours = float(sys.argv[4])
end = start + hours * 3600
sys.path.insert(0, str(repo))
from tracker.alert_grader import AlertGrader                           # noqa: E402
from tracker.alerts import AlertBook                                   # noqa: E402
from tracker.config import INSTANT_SOL                                  # noqa: E402
from tracker.live_context import events_between                        # noqa: E402
from tracker.live_tries import LiveTries, LiveTry                      # noqa: E402
from tracker.scanner import LiveRunner                                 # noqa: E402
from tracker.store import Store                                        # noqa: E402

FREEZE = "REHEARSAL"
# Made-up ideas (NOT tested, NOT the lab's): registered idea ids so the reasons are worded, thresholds picked only to
# give a handful of alerts per hour. Free mode: trade clues exist only at 10 min.
DEMO = [("DEMO-H3@T10", "H3", "n_buyers", "high", "trade", 10, 300.0),
        ("DEMO-H4a@T10", "H4a", "net_sol_last1m", "high", "trade", 10, 12.0),
        ("DEMO-H11b@T2", "H11b", "has_web", "eq1", "all", 2, 1.0)]

# 1. a read-only copy of the real data (sqlite backup is safe while the tracker writes)
real_src = repo / "data" / "v1"
real = out / "real" / "v1"
if not (real / "tracker.db").exists():
    shutil.rmtree(real, ignore_errors=True)
    real.mkdir(parents=True)
    src = sqlite3.connect("file:" + quote((real_src / "tracker.db").as_posix(), safe="/:") + "?mode=ro", uri=True)
    dst = sqlite3.connect(real / "tracker.db")
    src.backup(dst)
    dst.close()
    src.close()
    for sub in ("candles", "events", "snapshots", "trades"):
        shutil.copytree(real_src / sub, real / sub)
    print("copied the real data (read-only source)")

# 2. replay [start, end) through a fresh Store into a LiveRunner with the DEMO ideas, ticking every 2 s of event time
demo = out / "demo"
shutil.rmtree(demo, ignore_errors=True)
(demo / "lab" / FREEZE).mkdir(parents=True)
ev = [e for e in events_between(real, start, end) if e[2] != "runner"]
print(f"{len(ev)} events over {hours} h from {sys.argv[3]} UTC")


class Clock:
    t = start


clock = Clock()
store = Store(demo / "v1", clock=lambda: clock.t)
tries = LiveTries("live", "REHEARSAL: made-up DEMO ideas on a copy of real coins", FREEZE,
                  [LiveTry({"try": tid, "idea": {"id": iid, "clue": clue, "kind": kind, "group": group}, "moment": m,
                            "cutoff": None, "threshold": thr}) for tid, iid, clue, kind, group, m, thr in DEMO])
logs = []
runner = LiveRunner(store, demo / "v1", demo / "lab", log=logs.append, clock=lambda: clock.t,
                    tries_loader=lambda d, trade_feed: tries)
runner.start(background=False)
next_tick = start
t0 = time.time()
for t, _, kind, x in ev:
    while t >= next_tick:
        runner.tick(next_tick)
        next_tick += 2
    clock.t = t
    if kind == "launch":
        store.add_coin(dict(x, migrated=None, instant=1 if (x.get("sol_amount") or 0) >= INSTANT_SOL else 0))
    elif kind == "migrate":
        store.mark_migrated(x["mint"], x["migrated"])
    elif kind == "snapshot":
        store.append("snapshots", x, t)
    elif kind == "download":
        store.append("trades", x, t)
        store.finish(x["mint"], "trades", x.get("age"), 2)
while next_tick <= end:
    runner.tick(next_tick)
    next_tick += 2
clock.t = end
runner._flush_counts(end)
print(f"replay {time.time() - t0:.0f} s; live part: {runner.state}; {runner.status_text(end)}")
runner.stop()
store.flush()

# 3. grade with the tracker's real saved candles (no network: coins it didn't fetch stay "pending")
book = AlertBook(demo / "v1" / "alerts.db")
now = time.time()
graded = AlertGrader(book, store, real, http=None, log=print).grade_due(now)
alerts = book.recent(limit=100000)
by_try = {}
for a in alerts:
    by_try.setdefault(a["try_id"], []).append(a)
for tid, xs in sorted(by_try.items()):
    g = [a for a in xs if a["runner"] is not None]
    print(f"  {tid}: {len(xs)} alerts, {len(g)} graded, {sum(a['runner'] for a in g)} ran 10x, "
          f"{sum(1 for a in xs if a['grade_note'])} with a note")
print(f"alerts {len(alerts)}, graded now {graded}; log lines {len(logs)}; non-alert log: "
      f"{[l for l in logs if 'ALERT' not in l][:4]}")
book.close()
store.close()

# 4. the lab files the scorecard reads: live.json + a freeze.json whose base = the real share of 10x coins at each
#    moment among the coins launched in the same window (from the tracker's own grades)
db = sqlite3.connect(real / "tracker.db")
base = {}
for m in {d[5] for d in DEMO}:
    # as the lab counts it: every coin launched in the window (not instant copies); not graded = did not run
    n = db.execute("SELECT COUNT(*) FROM coins WHERE created >= ? AND created < ? AND COALESCE(instant, 0) = 0",
                   (start, end)).fetchone()[0]
    k = db.execute("SELECT COUNT(DISTINCT g.mint) FROM grades g JOIN coins c ON c.mint = g.mint WHERE g.audit = 0 "
                   "AND g.runner = 1 AND g.moment = ? AND c.created >= ? AND c.created < ? "
                   "AND COALESCE(c.instant, 0) = 0", (m, start, end)).fetchone()[0]
    base[m] = (k or 0) / n if n else None
db.close()
(demo / "lab" / "live.json").write_text(json.dumps({"freeze": FREEZE, "tries": [d[0] for d in DEMO],
                                                    "note": "REHEARSAL -- made-up DEMO ideas"}), encoding="utf-8")
(demo / "lab" / FREEZE / "freeze.json").write_text(json.dumps(
    {"rehearsal": True, "tries": [{"try": d[0], "learn": {"base": base[d[5]]}} for d in DEMO]}), encoding="utf-8")
print("base (share of 10x coins in the window):", {m: (f"1 in {1 / b:.0f}" if b else None) for m, b in base.items()})
