"""Read-only, part 5: + flat candles (o=h=l=c: the price never moved) don't count."""
import sys
sys.argv = sys.argv[:2]
exec(open("spike_explore4.py").read().split("VARIANTS = {")[0])

def held_peak2(e, L, wick, skip_flat):
    if skip_flat:
        L = [c for c in L if not (c[1] == c[2] == c[3] == c[4])]
    return held_peak(e, L, wick)

out = {}
for vn, wick, flat in [("2 in a row, top<=3x open/close", 3, False), ("+ flat candles ignored", 3, True),
                       ("2 in a row (top = high) + flat ignored", None, True)]:
    kept = set(); p24_hi = 0
    for (m, mo), g in grades.items():
        if g["audit"] or coins[m]["instant"] or m in bad_books:
            continue
        e, L, prev = path_for(m, mo)
        pk, first = held_peak2(e, L, wick, flat)
        if pk >= MULT * e:
            kept.add((m, mo))
        elif L and L[-1][4] / e >= MULT:
            p24_hi += 1
    out[vn] = kept
    print(f"{vn:40s} " + " ".join(f"m{mo}:{sum(1 for x in kept if x[1] == mo):3d}" for mo in MOMENTS)
          + f" | distinct coins {len({x[0] for x in kept})} | not-runner rows ending >=10x: {p24_hi}")
a, b = out["2 in a row, top<=3x open/close"], out["+ flat candles ignored"]
print("dropped by ignoring flat candles (minute 5):", sorted(m[:12] for m, mo in a - b if mo == 5))
print("dropped by ignoring flat candles (all moments, coins):", len({m for m, mo in a - b}))
