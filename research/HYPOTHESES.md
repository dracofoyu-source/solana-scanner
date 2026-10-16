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
- **The rows that count:** `graded` and `assumed_no` (a coin that was never a grading candidate counts as "did not
  run", spec §8). Left out: `pending`, `incomplete`, `unlabeled` (early fakes that were never fetched), `not_new` (old
  tokens the feed reported as new launches, such as USDC and JUP). `instant` coins (copycat coins that graduate in
  their launch second) are reported on a separate line and are not part of the main tests: they have no trade data.
- **The time split:** coins are ordered by launch time. The **learn period** is the first ~60% of days; **check A**
  is the next ~20%; **check B** is the last ~20%. Check A and check B **are not looked at** until the learn-period work
  is frozen: the idea, its threshold, the clue-code version and the git commit.
- **The bar (spec §9):** a threshold passes only if, on BOTH check A and check B:
  - it gives **at least 1 runner in 20 alerts**, with **at least 30 alerts** in each check period, AND
  - the **paper money test doesn't lose money**. Each alert is a $50 paper buy at the entry price, with pump.fun's
    real fees and curve slippage. It sells at 10x, or at the 24 h price (0 if the coin is dead or can't be sold).
  - If the top 2 coins make more than half of the paper profit, the result is flagged **lottery** on the card.
- **No passing threshold means no alerts.** The card then says so. A near miss is still a miss.
- **Many tries:** about 13 ideas x 3 moments is ~40 tries, so one of them can look good by luck. The two separate check
  periods are the guard against that. The report lists every try, including the failures.
- **Never used:** date, hour, weekday or anything else calendar-based.

## Ideas (one line each: name -- clue(s) -- direction expected -- why)

Each single-clue idea picks its threshold on the learn period only: the top 1% of coins by the clue in the expected
direction, with the 0.1% and 5% cut-offs reported alongside. The threshold is then frozen and carried to the checks.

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
| H11 | Socials | `socials`, `has_web` | **has** socials or a website -> more runners | A little effort from the creator. Weak: cheap to fake |
| H12 | Creator track record | `creator_graduated`, `creator_runners`, `creator_launches` | a creator with **past graduations or runners** -> more runners; **many launches and none graduated** -> fewer | Serial launchers spray coins; a proven creator has an audience |
| H13 | Combined model | all clues above + `creator_buy_sol`, `price_x`, `mc_usd`, `liq_usd`, `m5_txns`, `h1_vol`, `chg_m5`, `boosted`, `graduated_by_t` | the model's score: **higher** -> more runners | Logistic regression and gradient boosting (scikit-learn), one model per moment, trained on the learn period only |

For H13 the threshold is the score cut-off that gives the top 1% on the learn period, with 0.1% and 5% also reported.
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
- **Trades are complete only for busy coins**: 30+ trades in the last 5 minutes at 10 min, graduates, and a 1-in-10
  sample of early fakes. A quiet coin has no trade clues (`None`, never 0). The trade ideas (H1-H9) are therefore
  really "among busy coins".
- **Old tokens in the launch feed:** the feed sometimes reports an established token as a new launch (87 on 15 Oct).
  They are labelled `not_new` and kept out of every test and out of the context (creator history, bot wallets).
