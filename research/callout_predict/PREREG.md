# Callout top prediction: locked rules (pre-registration), Part 1 backtest

**Written Fri 23 Oct 2026, 11:05-11:40 UTC (07:05-07:40 Toronto), BEFORE any label (how high a post went) was
computed.** This file is committed together with the code that follows it. The git commit time is the proof that it
came first. Plan and owner answers: `docs/superpowers/plans/2026-10-22-callout-predict-and-buy-PLAN.md`.

**One shot.** After the held-back test runs, nothing below changes: no inputs, contenders, settings or bar. **Bug
rule:** if the code turns out not to do what this file says, only that is fixed. Then the whole test is re-run, and
both results plus the fix commit are reported. Any other change needs a new pre-registration, tested on new posts.

## 0. What was already known (disclosure)
- Research rounds 1-3 (`research/callouts/`, 20-22 Oct) already looked at these same posts. They found that $25K+
  calls dump first less often, that younger calls are slightly better, and they looked at crowding, bundles and
  rating bands (round 3: "Strong" did worse than "Good").
- So the market-cap and age inputs, and the market-cap x age table, were chosen knowing those findings. **This
  backtest is not fully blind. The forward test on new posts (section 9) is the clean check.**
- Before writing this file I looked only at counts that say nothing about outcomes: posts, channels, which coins have
  candles and how long the candles reach. No price after any post was compared to the price at the post.

## 1. Data (pinned)
- `research/callout_predict/_data/pull-20261023-105954.tsv.gz`, sha256
  `e467cd4e7cea71b28e84c484dd989e853bffac2946f000a48ec50c2d9a80ec26`.
- Made by `pull.py` (server read-only) at 2026-10-23 10:59:54 UTC.
- It holds: 1,548 Discord posts (state.db `tracked`, 17 Oct 01:01 to 23 Oct 10:56 UTC), the tracker's coin rows,
  every saved candle fetch, and every saved DexScreener snapshot for those coins.
- Outcome-free counts:
  - 1,036 posts at ref_mc >= $25K. Of these, 691 have candles that reach >= 23 h past the post.
  - Of the 803 such posts older than 30 h, **102 have no 5-minute candles**. These are coins the tracker never marked
    busy (never graduated, no saved trades, never "x2 seen"), so it never fetched their 24 h history.
  - pump.fun answers the laptop with a Cloudflare challenge page, so they can't be fetched now. **They are left out.**
    This likely makes callouts look better than they are (see section 8, information I).

## 2. Which posts count ("gradeable")
1. A `tracked` row (both channels) with `ref_mc` (the bot's market cap at the post) >= 25,000.
2. Only the first post of a coin. A post of the same coin within 24 h after its last COUNTED post is dropped
   ("counted" = kept by rules 1 and 2, so this never depends on candle data).
3. The coin is in the tracker's coins (has `created`).
4. **Price at the post (reference):**
   - from the 1-minute list: the close of the last candle that ENDED at or before the post (`start + 60 <= t`), if
     that list was fetched at or after the post;
   - else from the 5-minute list, the same way (`start + 300 <= t`, fetched at or after the post);
   - else not gradeable ("no price at post").
5. **Coverage:** the newest fetch (1-minute or 5-minute) is at least 23 h after the post. Otherwise not gradeable.

## 3. What happened after the post (labels)
Candles after the post, the runner grader's way (`tracker.grader.grade`, with the post's reference candle end in place
of the buy time):
- every 1-minute candle starting at or after the reference candle's end and before t + 24 h;
- plus every 5-minute candle starting at or after the reference end, before t + 24 h, and ending after the 1-minute
  list ends (`start + 300 > c1m_end`).
- Pairs are taken in time order with `tracker.grader._next_candle` (the 5-minute candle over the last 1-minute
  candles is never a "second candle").

| Label | Rule |
|---|---|
| **Top** (`top_x`) | The best price **held on 2 candles in a row**: per pair `min(_top(a), _top(b))`, where `_top` caps a candle's top at `RUNNER_WICK_MAX` (3) x its own open/close. Starts at the reference price, so top_x >= 1. `top_x` = best / reference. |
| **Held low** (mirror) | `bottom(c) = max(low, min(open, close) / 3)`, and per pair `max(bottom(a), bottom(b))`. |
| **2x / 5x / 10x** | top_x >= 2 / 5 / 10. |
| **Dump first** | Walk the pairs in time order: up = held high >= 1.5 x reference, down = held low <= 0.5 x reference. The first pair with either decides. Down only = dump (1); up only or both in the same pair = 0; neither in 24 h = 0. |
| **Dip** (information only) | The lowest held low / reference, up to and including the pair that set the top (all pairs if top_x = 1). |
| **Non-standard curve** | `tracker.grader.nonstandard_curve(created, migrated, all 1-minute candles, all 5-minute candles)` true -> 2x = 5x = 10x = 0 and top_x = min(top_x, 1). Dump first is kept as measured. |

## 4. Inputs (only what was known before the post)
| Input | Formula |
|---|---|
| `x_mc` | log10(ref_mc) |
| `x_age` | log10(max(age_min, 0.5)), age_min = (t - created) / 60 |
| `x_grad` | 1 if `migrated` and migrated <= t, else 0 |

**Snapshot inputs.** Take the tracker's newest DexScreener snapshot of the coin with ts <= t and t - ts <= 1,800 s
(snapshot lines with no pair at all are skipped, as in research/callouts/build.py). In it, take the pair that is best
by (dex != "pumpfun", h1 volume), as in build.py. No snapshot = every snapshot input is missing. From it:

| Input | Formula |
|---|---|
| `x_h1` | log10(1 + clip(chg.h1, -99, 100000) / 100) |
| `x_m5` | the same for chg.m5 |
| `x_vol` | log10(1 + vol.h1 / ref_mc) |
| `x_liq` | min(liq / ref_mc, 2) |
| `x_buy` | buys_m5 / (buys_m5 + sells_m5), missing if 0 trades |
| `x_tx` | log10(1 + buys_m5 + sells_m5) |
| `x_soc` | number of socials |
| `x_web` | 1 if web else 0 |

- **Missing values:** every input missing in at least one learn post gets the learn median, plus a 0/1 "missing"
  column. A test post missing an input that is never missing in learn gets the learn median, with no column.
- **Not used:** the bot's score/rating. It meant 0-100 before 20 Oct 21:08 EDT and 1-10 after, so it is not one
  input. Rating bands are reported as information only (section 8, information G).

## 5. Split
Sort the gradeable posts by post time. **Learn** = the oldest floor(2n/3). **Test** = the rest. Test labels are read
only once, by the final run.

## 6. Contenders and how one is chosen
- **(a) Baseline:** every post gets the learn rate of each label.
- **(b) Table:**
  - Market-cap band: [25K, 40K), [40K, 75K), [75K, inf). Age band: < 5, [5, 15), >= 15 min.
  - Chance per cell = (positives in cell + 20 x learn rate) / (posts in cell + 20).
- **(c) Logistic:** scikit-learn `LogisticRegression(C=0.5, l2, lbfgs, max_iter=5000)` on standardized inputs (the
  scaler is fit on the fitting posts). One model per label.
- **Rare labels:** any label with fewer than 5 positives in the fitting posts uses the baseline for that label.
- **Choice:**
  1. Split learn by time: inner-fit = its oldest floor(2/3), inner-check = the rest.
  2. Fit (b) and (c) for 2x on inner-fit and compare their 2x Brier on inner-check. The lower wins; a tie goes to (b).
  3. The winner's type is refit on ALL learn posts, for all four labels (2x, 5x, 10x, dump).

## 7. What each post gets (logged later, owner only)
- **Chances:** 2x, 5x, 10x, dump first.
- **Likely-top range:** the 25th-75th percentile of top_x among learn posts in the coin's table cell (all learn
  posts if the cell has < 30), shown as market cap = ref_mc x top_x.
- **How sure:**
  - Low = any snapshot input missing, or the cell has < 30 learn posts.
  - High = the 2x chance is in the top or bottom 20% of the learn posts' 2x chances.
  - Medium = otherwise.

## 8. The pass bar (owner, 22 Oct: "Looser: 2x only")
**Definitions.**
- Brier = mean((p - y)^2). Skill = 1 - Brier(model) / Brier(baseline), both on the test posts.
- Bootstrap: 2,000 resamples of the test posts by coin (`numpy.random.default_rng(20261023)`). Lower bound = the 5th
  percentile of skill (one-sided 95%).

**The gate: the 2x chance must pass all three.**
- **C1, beats the average:** skill > 0 AND its lower bound > 0.
- **C2, honest numbers:**
  - Sort the test posts by 2x chance (ties by post time) and split them into 5 groups (`numpy.array_split`).
  - Every group with >= 30 posts must have |mean chance - real rate| <= 0.10.
  - At least 3 groups must be judged.
- **C3, separates posts:**
  - Split the test posts by time into an older half (first floor(n/2)) and a newer half.
  - In EACH half: rank by chance (highest first; ties by post time). The top floor(n_half/4) must reach 2x at least
    1.5x as often as the bottom floor(n_half/4), and strictly more often.

**Result.**
- **2x passes C1, C2 and C3 -> "BACKTEST PASSED".** Then the forward test (section 9) runs.
- **Otherwise: "it can't beat the average"**, and nothing goes further.

**Each other piece passes on its own** (owner only until then):
- Dump first: C1-C3 on the dump label. In C3, the quarter it calls most likely to dump must dump at least 1.5x as
  often as the least likely quarter, and strictly more.
- 5x and 10x: C1-C3 on their own labels.
- Range: the share of test posts whose top_x is within their range must be 40-60%.

**Information only (never part of the bar):**
- A. Counts: posts left out, by reason.
- B. Base rates in learn and test with the held rule, next to the single-highest-candle rule (to show how much the
  held rule lowers "2x").
- C. Which contender won on the inner check, and both Brier scores.
- D. Calibration table.
- E. Quarter rates.
- F. Count of non-standard curves.
- G. 2x rate by rating band (Weak/OK/Good/Strong) for test posts after 20 Oct 21:08 EDT.
- H. How-sure counts.
- I. For the 102 left-out posts: how many reached 2x on the bot's own 5-minute checks (`tracked.best`), next to the
  same number for the posts that were counted (shows the bias from leaving them out).

## 9. Forward test (only after a backtest pass)
1. Freeze: the same contender type, refit on ALL gradeable posts (learn + test). Baseline = their rates.
2. Every new post after the freeze gets its prediction the moment it is posted. It is graded 24 h later by these
   rules.
3. On at least 200 graded new posts: the same gate (C1-C3, halves = older/newer of those posts).
4. Customers only after it passes AND the owner says yes in chat.
5. Live grading needs pump.fun candles for every post, which only works from the server (the laptop gets a
   Cloudflare challenge). That needs the owner's OK when it is built.
