"""Stage 1, Task 10: does the tracker see the same launches as the spike recorder, and is it healthy?

Usage: python tests/compare_with_spike.py [from_ts] [to_ts]     (default: tracker's first coin -> 2 min ago)
Pass = launch and graduation counts within 1% over the same window (tracker gaps excluded).
"""
import gzip
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPIKE, V1 = ROOT / "data", ROOT / "data" / "v1"


def events(folder, t0, t1, gaps):
    creates, migrates = set(), set()
    for path in sorted((folder / "events").glob("*.jsonl.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                ts = d.get("ts") or d.get("created")
                if ts is None or not t0 <= ts <= t1 or any(a <= ts <= b for a, b in gaps):
                    continue
                if d.get("ev") == "create":
                    creates.add(d["mint"])
                elif d.get("ev") == "migrate":
                    migrates.add(d["mint"])
    return creates, migrates


def main():
    db = sqlite3.connect(V1 / "tracker.db")
    first = db.execute("SELECT MIN(created) FROM coins WHERE source='live'").fetchone()[0]
    t0 = float(sys.argv[1]) if len(sys.argv) > 1 else first
    t1 = float(sys.argv[2]) if len(sys.argv) > 2 else time.time() - 120
    gaps = [(a, b) for a, b, _ in db.execute("SELECT start, end, reason FROM gaps")]
    print(f"window {time.strftime('%d %b %H:%M', time.localtime(t0))} -> {time.strftime('%d %b %H:%M', time.localtime(t1))}"
          f" ({(t1 - t0) / 3600:.1f} h); tracker gaps excluded: {len(gaps)} "
          f"({sum(b - a for a, b in gaps) / 60:.0f} min)")
    sc, sm = events(SPIKE, t0, t1, gaps)
    tc, tm = events(V1, t0, t1, gaps)
    for name, s, t in (("launches", sc, tc), ("graduations", sm, tm)):
        diff = abs(len(s) - len(t)) / max(1, len(s)) * 100
        print(f"{name:12} spike {len(s):6}  tracker {len(t):6}  diff {diff:4.2f}%  {'PASS' if diff <= 1 else 'FAIL'}"
              f"  only-spike {len(s - t)}  only-tracker {len(t - s)}")

    print("\ntracker checkpoints (state: 0 pending, 1 queued, 2 done, 3 skipped, 4 dropped):")
    for kind, state, n in db.execute("SELECT kind, state, COUNT(*) FROM checkpoints GROUP BY kind, state"):
        print(f"  {kind:8} {state}  {n}")
    print("\ntrade fetches by coin age (done / skipped / dropped / retired; dropped share of fetches that passed the gate):")
    for age, done, skip, drop, ret in db.execute(
            "SELECT age_min, SUM(state=2), SUM(state=3), SUM(state=4), SUM(state=5) FROM checkpoints WHERE kind='trades' "
            "AND due < ? GROUP BY age_min", (t1,)):
        print(f"  {age:4.0f} min  {done:6} / {skip:6} / {drop:6} / {ret:6}   dropped {drop / max(1, done + drop) * 100:4.1f}%")
    n, oldest = db.execute("SELECT COUNT(*), MIN(due) FROM checkpoints WHERE kind IN ('grade1m','grade5m') "
                           "AND state IN (0,1) AND due <= ?", (time.time(),)).fetchone()
    print(f"\ngrading backlog: {n}" + (f" (oldest {(time.time() - oldest) / 60:.0f} min)" if n else ""))
    print("grades:", db.execute("SELECT COUNT(DISTINCT mint), SUM(runner), SUM(coarse) FROM grades WHERE audit=0").fetchone(),
          "(coins, runner-moments, coarse)  incomplete coins:",
          db.execute("SELECT COUNT(*) FROM coins WHERE graded=2").fetchone()[0])
    hours = max(1e-9, (t1 - t0) / 3600)
    saved = db.execute("SELECT COUNT(*), SUM(trades_saved) FROM coins WHERE trades_saved>0 AND source='live'").fetchone()
    print(f"trade-saved coins {saved[0]} ({saved[0] / hours:.0f}/h), trades {saved[1] or 0}")
    out = V1 / "tracker.out"
    if out.exists():
        text = out.read_text(encoding="utf-8", errors="replace")
        status = [l for l in text.splitlines() if " status " in l]
        print(f"429 log lines: {text.count('http 429')}  thread restarts: {text.count('had stopped')}  "
              f"real error lines: {sum(1 for l in text.splitlines() if 'error' in l and ' status ' not in l)}")
        if status:
            calls = re.search(r"pump=\{'calls': (\d+)", status[-1])
            start = re.match(r"(\S+ \S+)", text).group(1)
            mins = (time.time() - time.mktime(time.strptime(start, "%Y-%m-%d %H:%M:%S"))) / 60
            if calls:
                print(f"pump.fun calls/min since start: {int(calls.group(1)) / max(1, mins):.1f} (budget 20)")
            print("last status:", status[-1][:300])


if __name__ == "__main__":
    main()
