# Stage-2 ideas, written down BEFORE any results (registered 15 Oct 2026)

Why this file exists: it is easy to fool yourself by trying many ideas and keeping whichever looks good on the same
data. So every idea is written here, with the direction we expect, **before** the dataset is looked at for results.
An idea added later gets a date and is tested only on data recorded after that date.

Nothing has been looked at yet: on 15 Oct the dataset builder ran once, as a check that it works (row counts, memory,
data problems). Every label was still `pending` (grades start on the evening of 16 Oct), so no result could be seen.

## The rules every test follows

- **What counts as a runner:** the price reaches **10x the entry price within 24 h of the alert**. Entry is the close
  of the 1-minute candle at T+1 min (spec §8).
- **The moments:** an alert can fire at T = 2, 5 or 10 minutes after launch. Each idea is tested at each moment
  separately, using only what was known at T (the dataset builder enforces this).
- **The rows that count:** only coins launched after the 15 Oct trade-schedule change (`meta_era = v2`, from 15 Oct
  19:50 UTC). The overnight spike and the old 2/5/10-minute schedule saved trades by different rules, so those rows
  are kept in the file for checks only. Within v2, the labels that count are `graded` and `assumed_no` (a coin that
  was never a grading candidate counts as "did not run", spec §8). Left out:
  - `pending`, `incomplete` and `grade_failed` (a candidate whose grade never came);
  - `not_alertable`: graded, but the coin hadn't traded by T;
  - `unlabeled`: early fakes that were never fetched;
  - `not_new`: old tokens the feed reported as new launches, such as USDC and JUP.

  `instant` coins (copycat coins that graduate in their launch second) are reported on a separate line and are not
  part of the main tests: they have no trade data.
- **Each row counts `meta_weight` times.** Stage 1 downloads trades at 10 min for every busy or graduated coin, but
  only for a fixed 1 in 10 of the "early fakes" (busy earlier, quiet at 10 min). So:
  - a sampled early fake stands for 10 coins (weight 10);
  - an early fake outside the sample counts 0 times, even if it was graded some other way, because the sample already
    stands for it. The same goes for a coin whose 10-minute download was lost.
  - every other coin counts once.

  Without the weights, the hardest "no" coins (fast starts that die) would be 90% missing, and hit rates would look
  better than they are.
- **Which coins a trade idea can alert on:** trade clues (H1-H9, and the trade part of H13) exist at moment T only for
  coins that were **busy by T** (`busy_by_t = 1`: some snapshot by T showed 30+ trades in 5 minutes, or the coin had
  graduated). The coin must also have its complete trade history from launch to T. This is the "trade group" at T.
  A trade group coin whose download was incomplete (`meta_trades_ok = 0`) still counts but is never alerted.
- **Whether a trade clue is missing is never used as a signal.** That fact depends on the download rule, not on the
  coin. Models train and score only on rows whose trade clues are present; the other rows of the group count as "not
  alerted". Missing snapshot clues are fine to use as they are: snapshots are taken on a fixed schedule, so whether
  one exists is known at T.
- **The only inputs a test may use** are the columns in `tracker.dataset.CLUE_COLUMNS`. Never `mint`, `created`, the
  label columns or any `meta_` column.
- **Base rate:** at each moment, the weighted share of runners among the rows that count in that idea's group. That is
  the trade group for H1-H9 and H13, and all counted rows for H10-H12.
- **The time split:** coins are ordered by launch time. The **learn period** is the first ~60% of days; **check A**
  is the next ~20%; **check B** is the last ~20%. Check A and check B **are not looked at** until the learn-period work
  is frozen: the idea, its threshold, the clue-code version and the git commit.
- **The bar (spec §9):** a threshold passes only if, on BOTH check A and check B:
  - it gives **at least 1 runner in 20 alerts**, with **at least 30 alerts** in each check period, AND
  - the **paper money test doesn't lose money**. Each alert is a $50 paper buy at the entry price, with pump.fun's
    real fees and curve slippage. It sells at 10x, or at the 24 h price (0 if the coin is dead or can't be sold).
    The exact money rules (written 16 Oct, before any results; code: `tracker/money.py`):
    - **Size:** $50 in total per alert, at the SOL price from the coin's snapshot at T. That covers the buy, its fee
      and the network cost.
    - **Buy:** at the grade's entry price (the 1-minute close at T + 1 min).
    - **Sell:** a runner sells at exactly 10x entry at the minute it got there; anything else sells at its 24 h price.
    - **Pools:** bonding curve (30 virtual SOL / 1.073B tokens), or PumpSwap (84.985 SOL / 206.9M tokens) once the
      coin has graduated by that minute. The pool's depth follows from the price, so the $50 order's own price slip
      is included.
    - **Fees:** curve 1.25%; PumpSwap 1.25% down to 0.30% by market cap (pump.fun's fee page, dated 8 Oct 2026),
      plus 0.0002 SOL network cost per transaction.
    - **Total loss (-$50)** for an alert on a coin with no grade (`assumed_no`) or no 24 h price: the cautious
      choice, since we can't see what it would have sold for.
    - The profit is weighted like everything else (a weight-10 row is 10 alerts).
  - If the top 2 coins make more than half of the paper profit, the result is flagged **lottery** on the card.
  - **At least 3 different winning coins (owner, 16 Oct, before any results).** In each check period, at least 3
    different coins among the alerts must really have run 10x. One or two lucky coins can't carry an idea: a
    sampled early fake counts 10 times, so a single one could otherwise lift a weighted hit rate over 1 in 20 on its
    own. With fewer, the verdict is "too few winning coins" (wait for more days).
  - **Not luck (added 16 Oct, before any results).** In each check period, the runners among the alerts must be
    clearly above the period's base rate: p < 0.05 that luck alone would give at least that many.
    - The test is exact: each alert runs by chance at the base rate, and a row of weight w adds w runners when it
      runs. So one sampled coin of weight 10 is one chance, not ten.
    - Why it was added: on the made-up demo coins (with planted patterns), two tries on clues with no planted pattern
      (H9@T2, H4a@T10/5%) passed the original bar. Part of that came from made-up losers that were earning money,
      which has since been fixed; on today's made-up coins this rule changes nothing.
    - It is kept because the busy coins' base rate (~2-4%) sits close to the 1-in-20 bar and 135 tries give luck many
      chances, and it can only make the bar stricter.
    - A try that breaks only this rule is shown as "could be luck".
  - A period's verdict, worst first: "fail" (hit rate below 1 in 20, or the paper test loses), "could be luck", "too
    few winning coins", "too few alerts". "too few alerts" is judged before anything else in that period, so a
    20-alert period isn't failed on a tiny sample.
- **No passing threshold means no alerts.** The card then says so. A near miss is still a miss.
- **Freeze, then check (code: `tracker/lab.py`).**
  - `learn` reads only the learn period, fits every try and model, and freezes them in `data/lab/<freeze id>/`:
    - the thresholds, the models and the time cuts;
    - fingerprints of the dataset, the clue code (features / context / dataset), the test rules (lab / money) and
      each model file;
    - the git commit.

    The freeze file's own fingerprint is written to the log.
  - `check` scores check A and check B only for a freeze. It refuses if anything changed since the freeze: the
    freeze file, a model, the rules code, the clue code or the dataset file. So the bar or the money test can't be
    tweaked after a look.
  - Every learn and check is logged in `data/lab/lab_log.jsonl`, and each report says how many freezes were checked
    before it, so repeated looks can't be hidden.
  - `learn` refuses real data until the usable coins span **at least 7 days** (owner, 16 Oct: no real results before
    ~23 Oct).
- **Many tries:** the exact list (16 Oct, `tracker.lab.tries()`) is:
  - 10 ranked clues (H1, H2a, H2b, H3, H4a, H4b, H5, H7a, H7b, H8) x 3 cut-offs (top 1%, 0.1%, 5%);
  - 9 yes/no clues (H6, H9, H10a, H10b, H11a, H11b, H11c, H12a, H12b), one try each;
  - so 39 tries x 3 moments = **117 tries**, plus the H13 models (2 models x 3 cut-offs x 3 moments on check A, then
    the better one per moment and cut-off on check B: 9 more).

  With that many tries, some will look good by luck. The two separate check periods are the guard against that. The
  report lists every try, including the failures and the "no data" ones.
- **Ties:** when many coins share the threshold value (e.g. most have 0 snipers), all of them are alerted, so a "top
  1%" try can alert far more than 1%. The report shows the real share.
- **Yes/no clues** alert every coin with that value. H12c (serial launchers: 5+ earlier launches, none graduated) is
  expected to run LESS: it is reported as a warning and never alerts.
- **Never used:** date, hour, weekday or anything else calendar-based.

## Ideas (one line each: name -- clue(s) -- direction expected -- why)

Each single-clue idea picks its threshold on the learn period only: the top 1% of coins by the clue in the expected
direction, with the 0.1% and 5% cut-offs reported alongside. The ranking uses the weighted rows of that idea's group.
The threshold is then frozen and carried to the checks. H1-H9 and H13 rank only the trade group; H10-H12 rank all
counted rows.

| # | Name | Clue(s) at T | Expected direction | Why we expect it |
|---|------|--------------|--------------------|------------------|
| H1 | Speed | `trades_per_sol` | **fewer** trades per SOL raised -> more runners | The strongest public signal (Marino et al. 2026): real money arriving in few, larger trades |
| H2 | Fast fill | `secs_to_sol10`, `secs_to_sol20` | **fewer** seconds -> more runners | Demand that arrives fast |
| H3 | Many buyers | `n_buyers` | **more** distinct buyers -> more runners | Broad interest; costly to fake with funded wallets |
| H4 | Money still coming in | `net_sol_last1m`, `net_sol_last3m` | **more** net SOL in -> more runners | Momentum at the moment of the alert, not just at launch |
| H5 | Spread out | `top10_share` | **lower** share held by the top 10 -> more runners | Few big holders can dump on everyone |
| H6 | Creator holds | `creator_sold` | creator **has not sold** -> more runners | A creator selling early is the classic rug |
| H7 | Few snipers | `snipers_2s`, `sniper_sol_share` | **fewer** launch-second buyers / smaller share -> more runners | Insider snipers sell into the first buyers |
| H8 | Few bots | `bot_trade_share` | **lower** share of trades from wallets trading 5+ coins an hour -> more runners | Bot-heavy trading predicts lower odds (published) |
| H9 | Proven buyers | `proven_buyers` | **1 or more** wallets that bought a past runner early -> more runners | They found winners before. Only counted once that runner's grade existed |
| H10 | Original, not a copy | `same_name_1h`, `same_name_6h` | **no** same-name launch in the last hour -> more runners | Copycats of a trending name usually die |
| H11 | Socials | `socials`, `has_web`, `has_image` (added 16 Oct, before any results) | **has** socials, a website or an image -> more runners | A little effort from the creator. Weak: cheap to fake |
| H12 | Creator track record | `creator_graduated`, `creator_runners`, `creator_launches` | a creator with **past graduations or runners** -> more runners; **many launches and none graduated** -> fewer | Serial launchers spray coins; a proven creator has an audience |
| H13 | Combined model | all clues above + `creator_buy_sol`, `price_x`, `mc_usd`, `liq_usd`, `m5_txns`, `h1_vol`, `chg_m5`, `boosted`, `graduated_by_t` | the model's score: **higher** -> more runners | Logistic regression and gradient boosting (scikit-learn), one model per moment, trained on the learn period only |

H13 model settings (fixed 16 Oct, chosen on made-up coins only, before any real results):
- **Logistic regression:** every clue goes through sign(x)·log(1+|x|), then a median fill with "was missing" flags,
  then scaling. A missing value here is always one known at T, e.g. the coin hadn't reached 20 SOL yet. Rows without
  trade data never reach the models.
- **Gradient boosting:** 200 rounds, learning rate 0.05, 15 leaves, L2 = 1.0.
- **Both:** rows weighted by `meta_weight`; trained only on trade-group rows with complete trades.

For H13 the threshold is the score cut-off that gives the top 1% (with 0.1% and 5% also reported) on the **last 20%
of the learn period**. The models are trained on the first 80% only, so the cut-off comes from scores on coins they
never saw. A model's scores on its own training coins are far too confident: boosting memorizes them. Gradient
boosting always runs all 200 rounds (no early stopping).
The model with the better result on check A is the one carried to check B. If that model then fails on check B, the
other model is NOT tried there (that would be a second look).

## What is reported for every idea

At each moment, on the learn period, check A and check B, the report shows:
- the number of alerts;
- the runners among them, and that number as a share of the alerts;
- the base rate (all coins at that moment);
- the paper money result and the lottery flag.

Every coin's clues and label are in the dataset file, so any number can be re-checked.

## Known limits, written down now

- **The data is short.** Grades start on 16 Oct. About 7 days of grades are needed before the learn period is useful,
  and check A and check B each need at least 30 alerts.
- **Trades exist only for the trade group** (see the rules above). The trade ideas (H1-H9) are therefore really
  "among coins already busy by T". In the 15-16 Oct v2 data that is about 19% of coins at 2 min and 26% at 5-10 min,
  and most of them are early fakes, which is why the weights matter.
- **Days 1-2 (14-15 Oct) are not used for tests**: they come before the trade-schedule change. The learn period
  starts on 15 Oct at 19:50 UTC.
- **About 1 busy coin a day has a capped download** (17 over 15-16 Oct: thousands of trades in 10 minutes, so the
  newest-first download never reached the launch). Those coins have no trade clues and are never alerted by a trade
  idea, so a few of the biggest coins can't be caught this way. Live alerts would need the paid trade feed for them.
- **Old tokens in the launch feed:** the feed sometimes reports an established token as a new launch (87 on 15 Oct).
  They are labelled `not_new` and kept out of every test and out of the context (creator history, bot wallets).
