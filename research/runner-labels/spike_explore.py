"""Read-only: what do the one-candle "10x" spikes look like, and how many runners does each label rule keep?
Usage (server): nice python3 spike_explore.py ~/candle/solana-scanner
Never writes to the tracker's files (sqlite opened mode=ro, candle day files only read)."""
import collections, glob, gzip, json, sqlite3, statistics as st, sys

ROOT = sys.argv[1]
MOMENTS = [2, 5, 10, 15, 30, 60]
MULT, HORIZON = 10, 24 * 3600

db = sqlite3.connect(f"file:{ROOT}/data/v1/tracker.db?mode=ro", uri=True)
coins = {m: dict(created=c, migrated=mg, instant=i) for m, c, mg, i in db.execute(
    "SELECT mint, created, migrated, instant FROM coins WHERE graded=1")}
grades = {(m, mo): dict(runner=r, entry=e, peak=p, coarse=co, audit=a) for m, mo, r, e, p, co, a in db.execute(
    "SELECT mint, moment, runner, entry, peak, coarse, audit FROM grades")}

c1, c5 = {}, {}
for p in sorted(glob.glob(f"{ROOT}/data/v1/candles/*.jsonl.gz")):
    with gzip.open(p, "rt") as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            m = r.get("mint")
            if m in coins and isinstance(r.get("candles"), list):
                (c1 if r.get("interval") == "1m" else c5)[m] = [tuple(x) for x in r["candles"]]


def path_for(m, moment):
    """Same pieces as grader.grade: entry, and the merged later candles (with an interval tag)."""
    created = coins[m]["created"]
    a, b = c1.get(m, []), c5.get(m, [])
    t_alert = created + 60 * moment
    t_buy, end = t_alert + 60, t_alert + HORIZON
    base = a if a else b
    if not any(c[0] <= t_alert for c in base):
        return None
    entry = [c for c in base if c[0] <= t_buy][-1][4]
    if entry <= 0:
        return None
    a_end = a[-1][0] + 60 if a else t_buy
    later = sorted([c + (60,) for c in a if t_buy < c[0] <= end] +
                   [c + (300,) for c in b if c[0] > t_buy and c[0] + 300 > a_end and c[0] <= end])
    prev = [c for c in base if c[0] <= t_buy][-1]
    return entry, later, prev


# ---------- candidate rules: each returns True if the coin counts as a runner ----------
def r_now(e, L, prev, mig):
    return any(c[2] >= MULT * e for c in L)


def r_close(e, L, prev, mig):
    return any(c[4] >= MULT * e for c in L)


def r_two_closes(e, L, prev, mig):
    return any(L[i][4] >= MULT * e and L[i + 1][4] >= MULT * e for i in range(len(L) - 1))


def r_high_next(e, L, prev, mig):
    """a candle reaches 10x and the NEXT candle still trades at 10x or more (the price was there for 2 candles)"""
    return any(L[i][2] >= MULT * e and L[i + 1][2] >= MULT * e for i in range(len(L) - 1))


def r_two_highs_or_close(e, L, prev, mig):
    return r_high_next(e, L, prev, mig) or r_close(e, L, prev, mig)


def no_mig(width):
    def rule(e, L, prev, mig):
        if not mig:
            return r_now(e, L, prev, mig)
        return any(c[2] >= MULT * e for c in L if not (mig - width <= c[0] + c[5] / 2 <= mig + width))
    return rule


def cap(j):
    """a candle's top only counts up to j x the previous candle's close (a one-candle jump bigger than that is cut)"""
    def rule(e, L, prev, mig):
        last = prev[4]
        for c in L:
            if min(c[2], j * last) >= MULT * e:
                return True
            last = c[4]
        return False
    return rule


def held_close_or_two(e, L, prev, mig):
    """10x counts when the price is at 10x at the END of a candle that is followed by another candle trading at 10x"""
    return any(L[i][4] >= MULT * e and L[i + 1][2] >= MULT * e for i in range(len(L) - 1))


RULES = {
    "now (any candle top >= 10x)": r_now,
    "a candle CLOSES >= 10x": r_close,
    "2 candles in a row CLOSE >= 10x": r_two_closes,
    "2 candles in a row TOUCH >= 10x": r_high_next,
    "closes >=10x, next candle touches 10x": held_close_or_two,
    "skip candles within 2 min of migration": no_mig(120),
    "skip candles within 5 min of migration": no_mig(300),
    "one-candle jump capped at 3x": cap(3),
    "one-candle jump capped at 5x": cap(5),
}

# ---------- 1. does the copy match the stored grades? ----------
match = total = missing = 0
for (m, mo), g in grades.items():
    if g["audit"] or m not in coins:
        continue
    x = path_for(m, mo)
    if x is None:
        missing += 1
        continue
    total += 1
    match += int(r_now(x[0], x[1], x[2], None)) == g["runner"]
print(f"coins graded=1: {len(coins)}; with 1m candles saved {len(c1)}, with 5m {len(c5)}")
print(f"grade rows recomputed from saved candles: {total} (match the stored runner flag: {match}); "
      f"rows without saved candles: {missing}")

# ---------- 2. spike anatomy at minute 5 ----------
print("\n--- runners at minute 5: the first candle that reaches 10x ---")
kinds = collections.Counter()
mig_d = []
examples = []
for (m, mo), g in sorted(grades.items()):
    if mo != 5 or not g["runner"] or g["audit"] or coins.get(m, {}).get("instant"):
        continue
    x = path_for(m, mo)
    if not x:
        continue
    e, L, prev = x
    i = next(i for i, c in enumerate(L) if c[2] >= MULT * e)
    last = L[i - 1][4] if i else prev[4]
    jump = L[i][2] / max(last, 1e-30)
    nxt = L[i + 1] if i + 1 < len(L) else None
    kind = "jump>=10x" if jump >= 10 else "jump 3-10x" if jump >= 3 else "gradual"
    kinds[kind] += 1
    mig = coins[m]["migrated"]
    if mig and kind == "jump>=10x":
        mig_d.append((L[i][0] - mig) / 60)
    if kind == "jump>=10x" and len(examples) < 6:
        examples.append((m, e, L[max(0, i - 2):i + 3], mig, jump))
print(dict(kinds))
if mig_d:
    print(f"jump>=10x and migrated: {len(mig_d)}; minutes from migration: median {st.median(mig_d):.1f}, "
          f"within 2 min {sum(abs(d) <= 2 for d in mig_d)}")
for m, e, rows, mig, jump in examples:
    print(f"\n{m}  entry {e:.3g}  jump {jump:.0f}x  migrated {'-' if not mig else round(mig)}")
    for c in rows:
        print(f"   t={c[0]:.0f} ({'' if not mig else f'{(c[0] - mig) / 60:+.1f} min vs migration'}) "
              f"o/h/l/c = {c[1] / e:.2f} / {c[2] / e:.2f} / {c[3] / e:.2f} / {c[4] / e:.2f} x entry  [{c[5]} s]")

# ---------- 3. how many runners each rule keeps ----------
print("\n--- runners per alert moment under each rule (coins counted once per moment; 'instant' coins left out) ---")
res = {rn: collections.Counter() for rn in RULES}
kept_by_kind = {rn: collections.Counter() for rn in RULES}
kind_tot = collections.Counter()
for (m, mo), g in grades.items():
    if g["audit"] or m not in coins or coins[m]["instant"]:
        continue
    x = path_for(m, mo)
    if not x:
        continue
    e, L, prev = x
    mig = coins[m]["migrated"]
    k = None
    if r_now(e, L, prev, mig):
        i = next(i for i, c in enumerate(L) if c[2] >= MULT * e)
        last = L[i - 1][4] if i else prev[4]
        j = L[i][2] / max(last, 1e-30)
        k = "spike" if j >= 10 else "jump 3-10x" if j >= 3 else "gradual"
        kind_tot[(mo, k)] += 1
    for rn, fn in RULES.items():
        if fn(e, L, prev, mig):
            res[rn][mo] += 1
            if k:
                kept_by_kind[rn][(mo, k)] += 1
hdr = "rule".ljust(42) + "".join(f"{'m' + str(mo):>7s}" for mo in MOMENTS)
print(hdr)
for rn in RULES:
    print(rn.ljust(42) + "".join(f"{res[rn][mo]:7d}" for mo in MOMENTS))
print("\nwhat each rule keeps, by how the first 10x happened (minute 5 | minute 60):")
for rn in RULES:
    s = []
    for mo in (5, 60):
        s.append(" ".join(f"{k} {kept_by_kind[rn][(mo, k)]}/{kind_tot[(mo, k)]}" for k in ("gradual", "jump 3-10x", "spike")))
    print(f"  {rn:42s} {s[0]}  |  {s[1]}")
