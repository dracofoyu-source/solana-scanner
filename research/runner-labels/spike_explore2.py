"""Read-only, part 2: the spikes that survive "close"/"two candles" rules, and 1-min vs 5-min disagreement."""
import sys
sys.argv = sys.argv[:2]
src = open("spike_explore.py").read().split("# ---------- 1. does the copy")[0]
exec(src)


def first_hit(e, L):
    return next(i for i, c in enumerate(L) if c[2] >= MULT * e)


def show(m, mo, before=2, after=6):
    e, L, prev = path_for(m, mo)
    i = first_hit(e, L)
    mig = coins[m]["migrated"]
    print(f"\n{m} (minute {mo}) entry {e:.3g} migrated {'no' if not mig else 'yes'} candles after buy {len(L)}")
    for c in L[max(0, i - before):i + after]:
        tag = f"{(c[0] - mig) / 60:+7.1f}m vs mig" if mig else ""
        print(f"   {c[5]:3d}s {tag:16s} o/h/l/c = {c[1] / e:8.2f} {c[2] / e:8.2f} {c[3] / e:8.2f} {c[4] / e:8.2f}")


# 1. spikes kept by "closes >= 10x OR two candles touch 10x"
both = lambda e, L, p, m: r_close(e, L, p, m) or r_high_next(e, L, p, m)
kept = []
for (m, mo), g in sorted(grades.items()):
    if mo != 5 or not g["runner"] or g["audit"] or coins[m]["instant"]:
        continue
    e, L, prev = path_for(m, mo)
    i = first_hit(e, L)
    last = L[i - 1][4] if i else prev[4]
    if L[i][2] / max(last, 1e-30) >= 10 and both(e, L, prev, None):
        kept.append(m)
print(f"minute-5 spike runners still counted by 'a close >= 10x OR 2 candles touch 10x': {len(kept)}")
for m in kept[:12]:
    show(m, 5)

# 2. do the 1-min and 5-min series agree where they overlap?
bad = 0
n = 0
worst = []
for m in c1:
    a, b = c1[m], c5.get(m, [])
    if not a or not b:
        continue
    n += 1
    a_end = a[-1][0] + 60
    ratios = []
    for t, o, h, lo, c in b:
        if t + 300 > a_end:
            break
        inside = [x for x in a if t <= x[0] < t + 300]
        if not inside:
            continue
        hi1 = max(x[2] for x in inside)
        ratios.append(h / hi1 if hi1 > 0 else 1)
    if ratios and (max(ratios) > 2 or min(ratios) < 0.5):
        bad += 1
        worst.append((max(max(ratios), 1 / max(min(ratios), 1e-30)), m))
print(f"\ncoins with both 1m and 5m candles: {n}; where a 5-min candle's top differs >2x from the 1-min candles "
      f"inside it: {bad}")
worst.sort(reverse=True)
print("worst:", [(round(r, 1), m[:8]) for r, m in worst[:10]])

# 3. the 5-min tail: first 5-min candle after the 1-min data ends vs the last 1-min close
jumps = []
for m in c1:
    a, b = c1[m], c5.get(m, [])
    if not a or not b:
        continue
    a_end = a[-1][0] + 60
    tail = [c for c in b if c[0] + 300 > a_end]
    if tail:
        jumps.append((tail[0][4] / a[-1][4] if a[-1][4] > 0 else 1, m))
big = [j for j in jumps if j[0] >= 5]
print(f"\ncoins where the 5-min tail starts >= 5x above the last 1-min close: {len(big)} of {len(jumps)}")
for r, m in sorted(big, reverse=True)[:8]:
    a, b = c1[m], c5[m]
    a_end = a[-1][0] + 60
    tail = [c for c in b if c[0] + 300 > a_end]
    over = [c for c in b if c[0] <= a[-1][0]][-3:]
    print(f"  {m[:10]} last 1m t={a[-1][0]:.0f} close {a[-1][4]:.3g} | 5m same time: "
          f"{[(int(c[0]), f'{c[4]:.3g}') for c in over]} | tail starts t={tail[0][0]:.0f} close {tail[0][4]:.3g}")
