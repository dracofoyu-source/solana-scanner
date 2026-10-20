"""Read-only, part 4: the "held price" rule family, measured on every stored grade row."""
import sys
sys.argv = sys.argv[:2]
exec(open("spike_explore3.py").read().split("rules = {")[0])


def held_peak(e, L, wick):
    """Highest price the coin was at on two candles in a row (the 2nd starts after the 1st ends); a candle's top
    counts at most `wick` x its own open/close. Returns (peak, index of the first candle of the first 10x pair)."""
    top = lambda c: c[2] if wick is None else min(c[2], wick * max(c[1], c[4]))
    peak, first = e, None
    for i, a in enumerate(L):
        j = i + 1
        while j < len(L) and L[j][0] < a[0] + a[5]:
            j += 1
        if j >= len(L):
            continue
        b = L[j]
        h = min(top(a), top(b))
        peak = max(peak, h)
        if first is None and h >= MULT * e:
            first = i
    return peak, first


VARIANTS = {
    "now": None,
    "2 in a row (top = high)": dict(wick=None, books="unknown"),
    "2 in a row, top <= 3x open/close": dict(wick=3, books="unknown"),
    "2 in a row, top <= 2x open/close": dict(wick=2, books="unknown"),
    "2 in a row, top <= 3x, bad books -> 1m only": dict(wick=3, books="drop"),
}

rows = []
for (m, mo), g in grades.items():
    if g["audit"] or coins[m]["instant"]:
        continue
    e, L, prev = path_for(m, mo)
    kind = None
    if g["runner"]:
        i, j = first_jump(e, L, prev)
        kind = "spike" if j >= 10 else "jump3-10" if j >= 3 else "gradual"
    rows.append((m, mo, kind, e, L, L[-1][4] / e if L else 1.0))

print("runners per moment, and by how the first 10x happened (m5 | m60); unknown = coins left out as 'price lists disagree'")
for vn, v in VARIANTS.items():
    kept, p24_hi, unknown = set(), 0, set()
    for m, mo, kind, e, L, p24 in rows:
        if v is None:
            if kind:
                kept.add((m, mo))
            continue
        if m in bad_books:
            if v["books"] == "unknown":
                unknown.add(m)
                continue
            L = [c for c in L if c[5] == 60]
        pk, first = held_peak(e, L, v["wick"])
        if pk >= MULT * e:
            kept.add((m, mo))
        elif (L[-1][4] / e if L else 1) >= MULT:
            p24_hi += 1
    by = lambda mo, k: f"{sum(1 for r in rows if r[1] == mo and r[2] == k and (r[0], r[1]) in kept)}/{sum(1 for r in rows if r[1] == mo and r[2] == k)}"
    print(f"  {vn:44s} " + " ".join(f"m{mo}:{sum(1 for x in kept if x[1] == mo):3d}" for mo in MOMENTS)
          + f" | m5 grad {by(5, 'gradual')} jump {by(5, 'jump3-10')} spike {by(5, 'spike')}"
          + f" | m60 grad {by(60, 'gradual')} jump {by(60, 'jump3-10')} spike {by(60, 'spike')}"
          + f" | distinct coins {len({x[0] for x in kept})} | unknown coins {len(unknown)} | not-runner rows ending >=10x {p24_hi}")

print("\n--- minute-5 spikes still kept by '2 in a row, top <= 3x open/close' ---")
for m, mo, kind, e, L, p24 in rows:
    if mo == 5 and kind == "spike" and m not in bad_books:
        pk, first = held_peak(e, L, 3)
        if first is not None:
            print(f"\n{m[:12]} held peak {pk / e:.1f}x")
            for c in L[max(0, first - 2):first + 4]:
                print(f"   {c[5]:3d}s +{(c[0] - L[0][0]) / 60:7.1f}m  o/h/l/c = {c[1] / e:8.2f} {c[2] / e:8.2f} {c[3] / e:8.2f} {c[4] / e:8.2f}")
print("\n--- minute-5 'gradual' runners lost by it ---")
for m, mo, kind, e, L, p24 in rows:
    if mo == 5 and kind in ("gradual", "jump3-10") and m not in bad_books:
        pk, first = held_peak(e, L, 3)
        if first is None:
            i = next(i for i, c in enumerate(L) if c[2] >= MULT * e)
            print(f"  {m[:12]} {kind:8s} held peak {pk / e:5.1f}x; around first touch: " + "  ".join(
                f"[{c[1] / e:.1f} {c[2] / e:.1f} {c[3] / e:.1f} {c[4] / e:.1f}]" for c in L[max(0, i - 1):i + 3]))
