"""Read-only, part 3: real-looking runners near their 10x, and candidate composite rules."""
import sys
sys.argv = sys.argv[:2]
exec(open("spike_explore.py").read().split("# ---------- 1. does the copy")[0])
import random


def books_disagree(m, factor=2.0):
    """5-min candles whose top differs > factor x from the 1-min candles inside the same 5 minutes."""
    a, b = c1.get(m, []), c5.get(m, [])
    if not a or not b:
        return False
    a_end = a[-1][0] + 60
    for t, o, h, lo, c in b:
        if t + 300 > a_end:
            break
        inside = [x for x in a if t <= x[0] < t + 300]
        if inside:
            hi1 = max(x[2] for x in inside)
            if hi1 > 0 and not (1 / factor <= h / hi1 <= factor):
                return True
    return False


bad_books = {m for m in c1 if books_disagree(m)}


def first_jump(e, L, prev):
    i = next(i for i, c in enumerate(L) if c[2] >= MULT * e)
    last = L[i - 1][4] if i else prev[4]
    return i, L[i][2] / max(last, 1e-30)


def show(m, mo, before=3, after=5, note=""):
    e, L, prev = path_for(m, mo)
    i, j = first_jump(e, L, prev)
    print(f"\n{m[:12]} m{mo} jump {j:.1f}x {note} books_bad={m in bad_books}")
    for c in L[max(0, i - before):i + after]:
        print(f"   {c[5]:3d}s +{(c[0] - L[0][0]) / 60:7.1f}m  o/h/l/c = {c[1] / e:8.2f} {c[2] / e:8.2f} {c[3] / e:8.2f} {c[4] / e:8.2f}")


def moved(c, prevc):
    return c[4] != prevc[4] or c[2] != c[3]


def touch2(e, L):
    return any(L[i][2] >= MULT * e and L[i + 1][2] >= MULT * e for i in range(len(L) - 1))


def touch2_moving(e, L, prev):
    """two candles in a row reach 10x, and in the second one the price really moved (not one flat repeated print)"""
    for i in range(len(L) - 1):
        a, b = L[i], L[i + 1]
        if a[2] >= MULT * e and b[2] >= MULT * e and b[2] != b[3]:
            return True
    return False


def drop_tail_if_bad(m, mo):
    """grade path without the 5-min tail when the two price books disagree"""
    x = path_for(m, mo)
    if x and m in bad_books:
        e, L, prev = x
        return e, [c for c in L if c[5] == 60], prev
    return x


rules = {
    "now": lambda m, mo: r_now(*path_for(m, mo), None),
    "2 in a row touch 10x": lambda m, mo: touch2(*path_for(m, mo)[:2]),
    "2 touch + books agree (else 1m only)": lambda m, mo: touch2(*drop_tail_if_bad(m, mo)[:2]),
    "2 touch, 2nd one moves + books agree": lambda m, mo: touch2_moving(*drop_tail_if_bad(m, mo)),
    "close>=10x + books agree": lambda m, mo: r_close(*drop_tail_if_bad(m, mo), None),
    "2 closes + books agree": lambda m, mo: r_two_closes(*drop_tail_if_bad(m, mo), None),
}

rows = []
for (m, mo), g in grades.items():
    if g["audit"] or coins[m]["instant"] or not g["runner"]:
        continue
    e, L, prev = path_for(m, mo)
    i, j = first_jump(e, L, prev)
    kind = "spike" if j >= 10 else "jump3-10" if j >= 3 else "gradual"
    rows.append((m, mo, kind))

print(f"coins whose 5-min and 1-min price books disagree (>2x somewhere): {len(bad_books)}")
print("\nrunners kept per rule (by how the first 10x happened)       minute 5            |  minute 60          | all moments")
for rn, fn in rules.items():
    kept = {(m, mo) for m, mo, k in rows if fn(m, mo)}
    parts = []
    for mo in (5, 60):
        parts.append(" ".join(f"{k[:4]} {sum(1 for x in rows if x[1] == mo and x[2] == k and (x[0], x[1]) in kept)}"
                              f"/{sum(1 for x in rows if x[1] == mo and x[2] == k)}" for k in ("gradual", "jump3-10", "spike")))
    tot = {mo: sum(1 for x in kept if x[1] == mo) for mo in MOMENTS}
    print(f"  {rn:38s} {parts[0]:28s} | {parts[1]:28s} | " + " ".join(f"m{mo}:{tot[mo]}" for mo in MOMENTS))

random.seed(3)
lost = [(m, mo) for m, mo, k in rows if mo == 5 and k == "gradual" and not rules["2 touch + books agree (else 1m only)"](m, mo)]
print(f"\n--- gradual minute-5 runners LOST by '2 touch + books agree' ({len(lost)}), a sample ---")
for m, mo in random.sample(lost, min(5, len(lost))):
    show(m, mo)
left = [(m, mo) for m, mo, k in rows if mo == 5 and k == "spike" and rules["2 touch, 2nd one moves + books agree"](m, mo)]
print(f"\n--- minute-5 spikes STILL kept by '2 touch, 2nd moves + books agree' ({len(left)}) ---")
for m, mo in left[:14]:
    show(m, mo, before=1, after=4)
