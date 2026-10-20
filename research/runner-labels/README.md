# Runner labels without one-candle spikes (20 Oct 2026)

**Owner's choice (20 Oct): "Held 2 candles".** A 10x now counts only when it is HELD: reached on two candles in a row
(the second one starts after the first ended), where a candle's top counts at most 3x its own open/close. A coin whose
5-minute and 1-minute pump.fun price lists disagree (> 2x for the same minutes) is "history incomplete" (graded=2, no
grades), like a truncated history. Code: `tracker/grader.py` (`grade`, `price_lists_disagree`), config
`RUNNER_WICK_MAX`, `PRICE_LISTS_MAX_DIFF`; existing grades re-graded with `tools/regrade.py`.

## Why
`research/SELL-HABITS.md` (Claude Workspace) found a third of the minute-5 "runners" were one 1-minute candle jumping
10x-4,000x. On the server's data (11,009 graded coins, 20 Oct) the fakes are of two kinds:
- **Dust prints**: one candle's top far above where it opened and closed (o 0.74 / h 40.6 / c 0.74 x the buy price),
  often at the migration minute, also hours later on dead coins. Not a price anyone could sell $50 at.
- **Two price lists**: for 69 coins pump.fun's 5-minute candles sit 50-400x away from its 1-minute candles for the
  very same minutes (often flat o=h=l=c for hours); the grade's hours 15-24 come from that 5-minute list.

The lab's $50 test sells at exactly 10x whenever `runner=1`, so every fake runner was a fake +$450 win.

## Measured (stored grades; "instant" coins left out; scripts in this folder, read-only on the server)
| rule | m2 | m5 | m10 | m15 | m30 | m60 | m5 smooth kept | m5 spikes removed |
|---|---|---|---|---|---|---|---|---|
| old: any candle top >= 10x | 258 | 198 | 158 | 144 | 129 | 130 | 114/114 | 0/65 |
| **held 2 candles, top <= 3x open/close, lists must agree (chosen)** | 182 | 135 | 92 | 83 | 68 | 59 | 101/114 | 45/65 |
| skip candles within 2 min of migration | 239 | 180 | 142 | 127 | 112 | 114 | 111/114 | 14/65 |
| must CLOSE >= 10x on 2 candles in a row | 144 | 110 | 83 | 77 | 58 | 55 | 84/114 | 50/65 |

"smooth" = the first 10x candle rose < 3x over the previous close; "spike" = >= 10x in that one candle. The 13 smooth
runners the chosen rule loses peaked at ~9.5-9.8x held (touched 10x once). Of the 20 minute-5 spikes it keeps, about
half look like real fast pumps (trading with ranges at 10x+ for minutes) and half are still dust (a jump then flat
prints) -- candles carry no volume, so that's as far as candles go. Ignoring flat candles (o=h=l=c) removed only 1 more
coin and made 8 "ended above 10x but not a runner" rows, so it was left out. The 24 h price (`p24`) now counts at
most the held peak, so an unconfirmed last print can't come back in through the money test.

## Re-grade (tools/regrade.py, all coins incl. instant)
Dry run 20 Oct: 65,595 grade rows re-graded from saved candles (0 coins skipped: every saved candle set gave back the
stored buy price), runner flag changed on 226 rows (112 coins), 69 coins -> history incomplete.
Runners m2 276 -> 197, m5 209 -> 143, m10 167 -> 99, m15 150 -> 86, m30 131 -> 70, m60 132 -> 61; runner coins 376 -> 247.

## The miss check (grades.audit = 1 had 0 rows)
Not a bug: the weekly audit (`main.py`, `AUDIT_EVERY_DAYS=7`, `AUDIT_N=200`) started its clock at the tracker's first
start (meta `last_audit` = 15 Oct 08:26 Toronto) and first fires on **Thu 22 Oct ~08:26 Toronto**: 200 random
non-candidate coins 24.5-72 h old, graded from 5-minute candles (`audit=1`, kept out of `is_runner`). 200 a week is
small: at a low base rate it may find 0-2 runners, too few to say how many the candidate rule misses.
