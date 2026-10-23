# Callout top prediction: held-back test result (2026-10-23 11:10:11 UTC)

Rules: PREREG.md (locked before this run). Data sha256 e467cd4e7cea71b2..; winner on the learn part: **logistic**. Posts: 691 gradeable = 460 learn + 231 test (test = posts from 2026-10-20 12:56 UTC on).

**FAILED: on the held-back posts it can't beat the average at 2x.**

## In plain words (added after the run; the numbers below are the run's own)
- **What was measured:** 691 callouts at $25K+, each with a full 24 h of price history after the post. The newest
  231 (posted 20 Oct 12:56 UTC to 22 Oct) were kept back as the test. Highs count only when held on 2 candles in a
  row. With that rule, 37% of the older posts reached 2x and 30% of the test posts did. (Counting a single highest
  candle gives 43% and 37%.)
- **2x, the gate: FAILED all three checks.**
  - Its guesses were slightly worse than giving every post the average (skill -1%).
  - For its favourite fifth of posts it said 55%, and 39% happened.
  - Its favourites beat the rest only in the older half of the test, not the newer half.
  - Even inside the learning data alone, the plain average beat both the table and the model. These inputs carry no
    usable 2x signal.
- **Dump first: half a signal.**
  - It ranks dump risk a little better than the average: skill +6.4%, with the 95% lower bound +1.6% (above zero).
  - The quarter it flags dumped first more often in both halves.
  - But its numbers ran too low. Dump-first rose from 43% of older posts to 49% of the test posts. So it fails its
    own "honest numbers" check: owner-only, never customers.
- **5x and 10x:** no better than the average.
- **Likely-top range:** honest (42% of tops fell inside the range; it needed 40-60%). But the 2x gate failed, so
  nothing goes further.
- **The 1-10 rating (information only):** in the test, 1 of 15 "Strong" posts reached 2x, vs 9 of 19 "Good", 15 of
  45 "OK" and 23 of 56 "Weak". It does not order 2x chances.
- **Left-out posts** (no 24 h history; the tracker never marked them busy): on the bot's own 5-minute checks, 20%
  reached 2x vs 26% of the counted posts. So real callout numbers are a bit worse than the ones above.
- **Bug check:** the price labels were recomputed against research round 1's own code. All 691 posts matched (single
  highest candle within 5% for every post, median ratio 1.000). No bug was found, so the result stands.

| label | real rate (test) | average it's compared to | skill | 95% lower bound | C1 beats average | C2 honest | C3 separates | passed |
|---|---|---|---|---|---|---|---|---|
| 2x (THE GATE) | 29.9% | 36.7% | -0.010 | -0.061 | no | no | no | **no** |
| 5x | 10.4% | 9.8% | -0.036 | -0.085 | no | yes | no | **no** |
| 10x | 3.5% | 3.3% | -0.038 | -0.076 | no | yes | no | **no** |
| dump first | 48.9% | 43.5% | +0.064 | +0.016 | yes | no | yes | **no** |

Likely-top range: contains the real top for 42.4% of test posts (needs 40-60%): **passed**.

## 2x: honest numbers (C2)

| group | posts | said | really | judged | ok |
|---|---|---|---|---|---|
| 1 | 47 | 23.5% | 23.4% | True | True |
| 2 | 46 | 32.4% | 23.9% | True | True |
| 3 | 46 | 37.3% | 34.8% | True | True |
| 4 | 46 | 43.0% | 28.3% | True | False |
| 5 | 46 | 55.4% | 39.1% | True | False |

## 2x: does it separate posts (C3)

| half | posts | quarter | best quarter 2x | worst quarter 2x | ok |
|---|---|---|---|---|---|
| older half | 115 | 28 | 28.6% | 17.9% | True |
| newer half | 116 | 29 | 41.4% | 37.9% | False |

## Information only (never part of the bar)

```
{
 "A left out": {
  "under $25K": 512,
  "no price at post": 263,
  "candles < 23 h after the post": 82
 },
 "B base rates": {
  "learn": {
   "n": 460,
   "2x held": 0.3673913043478261,
   "5x held": 0.09782608695652174,
   "10x held": 0.03260869565217391,
   "dump first": 0.43478260869565216,
   "2x single candle": 0.4326086956521739,
   "5x single candle": 0.11304347826086956,
   "median top": 1.6421264800138375
  },
  "test": {
   "n": 231,
   "2x held": 0.2987012987012987,
   "5x held": 0.1038961038961039,
   "10x held": 0.03463203463203463,
   "dump first": 0.48917748917748916,
   "2x single candle": 0.3722943722943723,
   "5x single candle": 0.11688311688311688,
   "median top": 1.4505713767735924
  }
 },
 "C inner check (2x Brier)": {
  "table": 0.2449511359436421,
  "logistic": 0.2393737839269949,
  "baseline": 0.23143682111386848,
  "winner": "logistic"
 },
 "F non-standard curves": {
  "learn": 3,
  "test": 2
 },
 "G 2x by rating band (test, since 20 Oct 21:08 EDT)": {
  "Good": {
   "n": 19,
   "2x": 0.47368421052631576
  },
  "OK": {
   "n": 45,
   "2x": 0.3333333333333333
  },
  "Strong": {
   "n": 15,
   "2x": 0.06666666666666667
  },
  "Weak": {
   "n": 56,
   "2x": 0.4107142857142857
  }
 },
 "H how sure (test)": {
  "High": 17,
  "Medium": 6,
  "Low": 208
 },
 "I left-out posts older than 30 h, bot's own 5-min checks": {
  "n": 112,
  "share best >= 2x": 0.19642857142857142,
  "counted posts, share best >= 2x": 0.25615050651230103
 },
 "snapshot found (test)": 0.9913419913419913
}
```
