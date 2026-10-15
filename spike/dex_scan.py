"""SPIKE: find candidate runners from the DexScreener snapshots alone (no network).

For every recorded coin, take the market cap at an early snapshot (the 'alert' checkpoint) and the highest market cap
seen at any LATER snapshot. Snapshots are minutes-to-hours apart, so this misses short spikes -- it only picks
candidates; candles then give the true answer.
Usage: python spike/dex_scan.py [alert_checkpoint_min]
"""
import collections
import gzip
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def mc_of(row):
    best = None
    for p in row["pairs"]:
        mc = p.get("mc") or p.get("fdv")
        if mc and (best is None or mc > best):
            best = mc
    return best


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    cp_alert = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    creates, migrated = {}, {}
    for name in sorted(os.listdir(os.path.join(ROOT, "data", "events"))):
        for line in gzip.open(os.path.join(ROOT, "data", "events", name), "rt", encoding="utf-8"):
            d = json.loads(line)
            if d["ev"] == "create":
                creates[d["mint"]] = d
            elif d["ev"] == "migrate":
                migrated[d["mint"]] = d["ts"]
    snaps = collections.defaultdict(dict)                 # mint -> cp -> first row
    for name in sorted(os.listdir(os.path.join(ROOT, "data", "dex"))):
        for line in gzip.open(os.path.join(ROOT, "data", "dex", name), "rt", encoding="utf-8"):
            d = json.loads(line)
            snaps[d["mint"]].setdefault(d["cp"], d)
    now = time.time()
    organic = {m: c for m, c in creates.items() if (c.get("solAmount") or 0) < 80}
    rows = []
    for m, c in organic.items():
        s = snaps.get(m, {})
        a = s.get(cp_alert)
        if not a or not mc_of(a):
            continue
        base = mc_of(a)
        later = [mc_of(r) for cp, r in s.items() if cp > cp_alert and mc_of(r)]
        rows.append((m, c, base, max(later, default=base), len(later)))
    print(f"organic coins {len(organic)}, with a {cp_alert}-min snapshot price {len(rows)}; "
          f"organic graduated {sum(1 for m in organic if m in migrated)}")
    for k in (2, 3, 5, 10):
        n = sum(1 for r in rows if r[3] >= k * r[2])
        print(f"  seen >= {k:>2}x after the {cp_alert}-min snapshot: {n} ({n / max(1, len(rows)) * 100:.2f}%)")
    big = sorted((r for r in rows if r[3] >= 3 * r[2]), key=lambda r: -r[3] / r[2])
    for m, c, base, hi, n in big[:15]:
        print(f"   {c.get('symbol','')[:12]:12} x{hi / base:6.1f}  mc ${base:,.0f} -> ${hi:,.0f}  grad={'Y' if m in migrated else '-'}"
              f"  age {(now - c['ts']) / 3600:.1f} h  {m}")


if __name__ == "__main__":
    main()
