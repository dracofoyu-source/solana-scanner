"""Copy what the callout prediction needs from the server, READ-ONLY: the server opens its databases with mode=ro,
reads its day files and streams the posted coins' rows back; it writes nothing. One gzip file lands in _data/.

Records (one per line, a tag, a tab, then JSON or the day file's own line):
  T  a Discord post (state.db tracked)         K  a bundle measurement (state.db kv bundle:<mint>)
  M  the tracker's coin row (created, migrated) C  a candle fetch line (v1/candles)   S  a snapshot line (v1/snapshots)

Run from the repo root:  python research/callout_predict/pull.py"""
import json
import pathlib
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "_data"
SSH = ["ssh", "-i", str(pathlib.Path.home() / ".ssh" / "candle_server"), "-o", "IdentitiesOnly=yes",
       "-o", "ConnectTimeout=20", "ubuntu@15.235.19.72", "nice -n 10 python3 -"]

SERVER_SCRIPT = r'''
import glob, gzip, json, os, sqlite3, sys
D = os.path.expanduser("~/candle/solana-scanner/data")
out = gzip.GzipFile(fileobj=sys.stdout.buffer, mode="wb", compresslevel=5)
def put(tag, text):
    out.write((tag + "\t" + text.rstrip("\n") + "\n").encode("utf-8"))
st = sqlite3.connect(f"file:{D}/discord/state.db?mode=ro", uri=True)
st.row_factory = sqlite3.Row
tracked = [dict(r) for r in st.execute("select * from tracked")]
for r in tracked:
    put("T", json.dumps(r))
for k, v in st.execute("select key, value from kv where key like 'bundle:%'"):
    put("K", json.dumps({"key": k, "value": v}))
mints = sorted({r["mint"] for r in tracked})
tr = sqlite3.connect(f"file:{D}/v1/tracker.db?mode=ro", uri=True)
tr.row_factory = sqlite3.Row
for i in range(0, len(mints), 500):
    part = mints[i:i + 500]
    q = "select mint, created, migrated, instant, graded from coins where mint in (%s)" % ",".join("?" * len(part))
    for r in tr.execute(q, part):
        put("M", json.dumps(dict(r)))
want = set(mints)
def mint_of(line):
    i = line.find('"mint":"')
    return line[i + 8:line.find('"', i + 8)] if i >= 0 else None
for kind, tag in (("candles", "C"), ("snapshots", "S")):
    for p in sorted(glob.glob(f"{D}/v1/{kind}/*.jsonl.gz")):
        try:
            with gzip.open(p, "rt", encoding="utf-8") as f:
                for line in f:
                    if mint_of(line[:80]) in want:
                        put(tag, line)
        except (EOFError, OSError):
            pass                       # today's file is still being written: everything before its end is kept
out.close()
'''


def main():
    OUT.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    dest = OUT / f"pull-{stamp}.tsv.gz"
    t0 = time.time()
    with open(dest, "wb") as f:
        r = subprocess.run(SSH, input=SERVER_SCRIPT.encode(), stdout=f, stderr=subprocess.PIPE, timeout=1800)
    if r.returncode:
        dest.unlink(missing_ok=True)
        sys.exit(f"pull failed ({r.returncode}): {r.stderr.decode(errors='replace')[-2000:]}")
    meta = {"file": dest.name, "pulled_utc": stamp, "seconds": round(time.time() - t0, 1),
            "bytes": dest.stat().st_size}
    (OUT / "latest.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps(meta))


if __name__ == "__main__":
    main()
