"""One-off (owner OK, 20 Oct 2026): re-grade every coin already graded with the grade rule of 20 Oct -- the 10x must
be HELD on two candles in a row, and a coin whose 5-minute and 1-minute price lists disagree is "history incomplete"
(graded=2, its grades removed, exactly as grader.grade5m_job now does). Uses only the candles the tracker saved (the
latest 1-minute and 5-minute fetch of each coin), never the network. A coin whose saved candles don't give back its
stored buy price, or that has no saved 5-minute candles, is left exactly as it is (listed). Audit grades are re-graded
from 5-minute candles only, like grader.audit_job.

    python tools/regrade.py data/v1            # dry run: what would change (opens tracker.db read-only)
    python tools/regrade.py data/v1 --apply    # tracker STOPPED: backup of tracker.db, then one transaction
"""
import argparse
import collections
import gzip
import json
import sqlite3
import sys
import time
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tracker.config import MOMENTS_MIN  # noqa: E402
from tracker.dataset import _files  # noqa: E402
from tracker.grader import grade, price_lists_disagree  # noqa: E402

FIELDS = ("entry", "peak", "runner", "mins_to_10x", "dip", "p24", "coarse")
QUIET_S = 70                     # the running tracker writes its heartbeat every 60 s


class TrackerRunning(RuntimeError):
    pass


def load_candles(data_dir, mints):
    """{mint: latest saved 1-minute list}, {mint: latest saved 5-minute list} for these coins."""
    books = {"1m": {}, "5m": {}}
    for p in _files(data_dir, "candles"):
        try:
            with gzip.open(p, "rt", encoding="utf-8") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    m, book = r.get("mint"), books.get(r.get("interval"))
                    if book is None or m not in mints or not isinstance(r.get("candles"), list):
                        continue
                    fetched = r.get("fetched") or 0
                    if m not in book or fetched >= book[m][0]:
                        book[m] = (fetched, [tuple(c) for c in r["candles"]])
        except (EOFError, OSError, zlib.error):        # a day file still being written ends mid-member
            pass
    return ({m: v[1] for m, v in books["1m"].items()}, {m: v[1] for m, v in books["5m"].items()})


def plan(data_dir):
    """What the 20 Oct rule makes of every graded coin. Reads only."""
    data_dir = Path(data_dir)
    db = sqlite3.connect(f"file:{data_dir / 'tracker.db'}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        created = dict(db.execute("SELECT mint, created FROM coins WHERE graded=1").fetchall())
        rows = collections.defaultdict(list)
        for r in db.execute(f"SELECT mint, moment, audit, {','.join(FIELDS)} FROM grades"):
            if r["mint"] in created:
                rows[r["mint"]].append(dict(r))
    finally:
        db.close()
    c1, c5 = load_candles(data_dir, set(created))
    out = {"coins": len(created), "updates": [], "incomplete": [], "skipped": [], "changed": set(),
           "before": collections.Counter(), "after": collections.Counter(), "coins_before": set(),
           "coins_after": set()}
    def count(m, key, graded_rows):                    # runners (not audit) per moment, and runner coins
        hits = [r["moment"] for r in graded_rows if r["runner"] == 1 and not r["audit"]]
        out[key].update(hits)
        if hits:
            out[f"coins_{key}"].add(m)

    for m in sorted(created):
        old = rows.get(m, [])
        count(m, "before", old)
        one, five = c1.get(m, []), c5.get(m)
        if five is None:
            out["skipped"].append(m)
            count(m, "after", old)
            continue
        if price_lists_disagree(one, five):
            out["incomplete"].append(m)
            continue
        new = []
        for r in old:
            g = grade(r["moment"], created[m], [] if r["audit"] else one, five)
            if g is None or g["entry"] != r["entry"] or g["coarse"] != r["coarse"]:
                new = None                             # these candles aren't the ones it was graded from
                break
            new.append({"mint": m, "moment": r["moment"], "audit": r["audit"], **{k: g[k] for k in FIELDS}})
        if new is None:
            out["skipped"].append(m)
            count(m, "after", old)
            continue
        out["updates"] += new
        out["changed"] |= {(m, u["moment"]) for u, r in zip(new, old) if u["runner"] != r["runner"]}
        count(m, "after", new)
    return out


def apply(data_dir, p, now=None):
    """Backup of tracker.db (sqlite's own backup, safe with the WAL), then the plan in one transaction."""
    data_dir = Path(data_dir)
    now = time.time() if now is None else now
    con = sqlite3.connect(data_dir / "tracker.db", isolation_level=None)
    try:
        hb = con.execute("SELECT value FROM meta WHERE key='heartbeat'").fetchone()
        if hb and now - float(hb[0]) < QUIET_S:
            raise TrackerRunning(f"the tracker beat {now - float(hb[0]):.0f} s ago: stop it first "
                                 f"(sudo systemctl stop candle-tracker), wait {QUIET_S} s, run again")
        (data_dir / "backups").mkdir(exist_ok=True)
        backup = data_dir / "backups" / f"tracker-before-regrade-{time.strftime('%Y%m%d-%H%M%S', time.gmtime(now))}.db"
        dst = sqlite3.connect(backup)
        con.backup(dst)
        dst.close()
        con.execute("BEGIN IMMEDIATE")
        con.executemany(f"UPDATE grades SET {','.join(f'{k}=?' for k in FIELDS)} WHERE mint=? AND moment=?",
                        [[u[k] for k in FIELDS] + [u["mint"], u["moment"]] for u in p["updates"]])
        for m in p["incomplete"]:
            con.execute("DELETE FROM grades WHERE mint=?", (m,))
            con.execute("UPDATE coins SET graded=2 WHERE mint=?", (m,))
        con.execute("COMMIT")
    finally:
        con.close()
    note = {"ts": now, "event": "regrade", "rule": "10x held on two candles in a row (top <= 3x open/close); "
            "price lists disagree -> history incomplete", "rows_updated": len(p["updates"]),
            "runner_changed": len(p["changed"]), "incomplete": len(p["incomplete"]), "skipped": len(p["skipped"]),
            "backup": str(backup)}
    with open(data_dir / "regrade_log.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(note) + "\n")
    return note


def report(p):
    print(f"graded coins: {p['coins']}; grade rows re-graded: {len(p['updates'])}; runner flag changed on "
          f"{len(p['changed'])} rows ({len({m for m, _ in p['changed']})} coins)")
    print(f"price lists disagree -> history incomplete: {len(p['incomplete'])} coins; left as they are (no saved "
          f"5-minute candles, or saved candles don't give the stored buy price back): {len(p['skipped'])} coins")
    print("runners per alert minute (not audit), now -> after:")
    for mo in MOMENTS_MIN:
        print(f"  minute {mo:3d}: {p['before'][mo]:5d} -> {p['after'][mo]:5d}")
    print(f"different runner coins: {len(p['coins_before'])} -> {len(p['coins_after'])}; "
          f"first skipped coins: {p['skipped'][:10]}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("data_dir")
    ap.add_argument("--apply", action="store_true", help="write (tracker stopped); without it: dry run")
    a = ap.parse_args()
    p = plan(a.data_dir)
    report(p)
    if a.apply:
        print("applied:", apply(a.data_dir, p))
    else:
        print("dry run: nothing written (add --apply with the tracker stopped)")


if __name__ == "__main__":
    main()
