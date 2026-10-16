# Stage 2b — The Tester Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the code that runs the honest prediction tests (learn → freeze → check A → check B, the bar, the paper money test, the lottery flag, `past_alerts.csv`), proven end to end on made-up coins only. Also fix the stage-2a review minors.

**Architecture:**
- `tracker/money.py` is a pure paper-trade calculator: pump.fun pool maths and fees.
- `tracker/synth.py` makes made-up datasets in the exact `tracker.dataset.COLUMNS` format, with planted patterns whose right answers are known.
- `tracker/lab.py` reads a dataset file only, never the tracker's live files:
  - picks the rows that count;
  - splits them by launch time;
  - fits thresholds and models on the learn period only;
  - freezes everything to `data/lab/<freeze_id>/`;
  - and only then scores check A and check B.
- Every learn, freeze and check run is logged, so the number of looks is on record.

**Tech Stack:** Python 3.14 stdlib + pandas 3.0, numpy 2.5, scikit-learn 1.9.1, joblib 1.6 (all installed). Tests are plain scripts (`python tests/run_all.py`).

**Spec:** `docs/superpowers/specs/2026-10-15-solana-runner-tracker-design.md`: §9 (the lab and the bar), §7, §8, §14.2. The registered rules in `research/HYPOTHESES.md` bind as tightly as the spec: they were written before results. The final review findings come from `docs/superpowers/plans/2026-10-15-stage2a-clues-dataset-ledger.md` (M1-M11).

## Global Constraints

- **The owner's rule (16 Oct): no real results are looked at before ~23 Oct.**
  - Everything is built and checked on made-up coins.
  - `python -m tracker.lab learn` on real data refuses unless the counted v2 rows span **≥ 7 days** (`MIN_LEARN_DAYS = 7`).
- **Read-only on the tracker:** the lab reads only dataset files and `data/v1/candles/`. It writes only under `data/lab/`. `tracker.db` is never written. The freeze lives in `data/lab/<freeze_id>/freeze.json`; stage 3 loads it into the tracker.
- **Check periods are never read before the freeze.**
  - `learn` drops every row whose launch time falls after the learn cut, before doing anything else.
  - `check` refuses to run without a freeze, or if the clue code (`features.py`, `context.py`, `dataset.py`) or the dataset file changed since it.
- **Rows that count** (HYPOTHESES.md): `meta_era == "v2"`, `label_status in ("graded", "assumed_no")`, `meta_weight > 0`. Each row counts `meta_weight` times. Inputs come only from `tracker.dataset.CLUE_COLUMNS`.
- **Time split by launch time** over the counted span: learn = first 60%, check A = next 20%, check B = last 20% (`SPLIT = (0.6, 0.2, 0.2)`).
- **The bar (spec §9)**, on BOTH check A and check B:
  - ≥ 30 alerts, counted as raw rows;
  - weighted runners / weighted alerts ≥ 1/20;
  - weighted paper profit ≥ 0.
  - **Lottery** = the top 2 coins make more than half of the paper profit.
- **Paper money test:** $50 per alert.
  - **Entry** = the grade's `entry` price at T + 1 min.
  - **Exit** at exactly 10x entry (runners), else at `p24 x entry` at 24 h.
  - **Total loss (−$50)** when the coin has no grade (`assumed_no`) or no p24.
  - **Fees:** bonding curve 1.25%; PumpSwap tiers by SOL market cap. Copied from `practice-trader/practice/fees.py`: "pump.fun/docs/fees dated 2026-10-08, read 2026-10-15".
  - **Network cost:** 0.0002 SOL per transaction.
  - **Curve:** x0 = 30 SOL, y0 = 1,073,000,000 tokens.
  - **PumpSwap after graduation:** x0 = 84.985 SOL, y0 = 206,900,000 tokens. Pool state follows from the price: x = √(price·k).
- **No date/hour/weekday clues.** The tracker never trades (no wallet, no keys). Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Work in a worktree, tests first.

## Review Focus

1. **Empty or tiny periods:** a period with no counted rows, or an idea with 0 alerts, gives `alerts_raw = 0` and fails the bar. No crash, no division by zero. (Task 6 test `test_empty_period_fails_cleanly`.)
2. **One sampled early fake carrying a pass:** a single weight-10 runner can lift a weighted hit rate past 1 in 20 on its own. The lottery flag must fire. (Task 6 test `test_one_heavy_runner_is_lottery`.)
3. **A clue that is empty for the whole learn period** (e.g. `proven_buyers` before any runner is known) gives threshold `None`, and the try reports "no data" and never passes. (Task 6 test `test_all_missing_clue_reports_no_data`.)
4. **A learn period with zero runners** leaves the models untrainable (sklearn rejects a single class). The try reports "not trainable", and the rest of the run goes on. (Task 7 test `test_single_class_not_trainable`.)
5. **Ties at the threshold** (most coins have `snipers_2s == 0`) can make a "top 1%" cut alert far more than 1%. The report shows the real alert share, and the same data always gives the same result. (Task 6 test `test_ties_report_true_share`.)

---

## File Structure
```
tracker/dataset.py     (modify) review minors M2, M7-M11; money-test label columns; grade-time + download-time honesty (M3, M4)
tracker/features.py    (modify) M7 odd values, M8 has_image, M9 sniper window
tracker/context.py     (modify) M3 runner visibility at its real grade time, M4 trades visible when downloaded
tracker/money.py       (new)    paper_trade(row, usd) -- pure pool maths + dated fee table
tracker/synth.py       (new)    make_rows(...) -> DataFrame in COLUMNS format with planted patterns
tracker/lab.py         (new)    counted rows, split, ideas, thresholds, metrics, bar, lottery, models, freeze, check, CLI
research/HYPOTHESES.md (modify) the exact try list, money-test rules, has_image, the 7-day guard -- before results
tests/test_money.py, tests/test_synth.py, tests/test_lab.py (new); tests/test_dataset.py, test_features.py, test_context.py (extend)
```

### Task 1: Dataset polish (review minors M2, M7-M11) + money-test columns

**Files:** Modify `tracker/features.py`, `tracker/dataset.py`, `research/HYPOTHESES.md`. Test `tests/test_features.py`, `tests/test_dataset.py`.

**Interfaces:**
- Produces:
  - new label-side columns `meta_entry_sol`, `meta_p24_x`, `meta_migrated_s` (migrated − created; empty if never) and `meta_sol_usd` (pair `px`/`pxn` from the latest snapshot ≤ T), inserted after `meta_why` in `COLUMNS`;
  - new clue `has_image` (in `SNAP_KEYS`, so it is in `CLUE_COLUMNS`);
  - new `label_status` value `grade_failed`;
  - summary key `quiet_skipped`.

- [ ] **Step 1: Failing tests:**
  - `test_odd_snapshot_values_become_none` (features): pair with `mc=-5, liq=-1, vol={"h1": -3}` gives `mc_usd is None and liq_usd is None and h1_vol is None`; `chg_m5=-40` stays `-40`; `tx={"m5": {"buys": "7"}}` gives `m5_txns is None`; `tx="junk"` and `vol=[1]` don't crash and give `None`.
  - `test_sniper_window_is_two_seconds` (features): buys at t0, t0+1 and t0+2 (none by the creator) give `snipers_2s == 2`.
  - `test_has_image` (features): `img: True` gives 1, `img: False` gives 0, no `img` gives `None`.
  - `test_grade_failed_label` (dataset): a candidate with no grade and `now > created + (GRADE_GIVE_UP_H + 2) * 3600` gets `grade_failed`; a younger one stays `pending`.
  - `test_money_columns_and_quiet_count` (dataset): R at T=2 has `meta_entry_sol == 1.0`, `meta_p24_x == 0.5`, `meta_sol_usd == 150.0` (fixture snapshot `px="0.0015", pxn="0.00001"`) and an empty `meta_migrated_s`; `summary["quiet_skipped"]` equals the number of (coin, moment) pairs with nothing seen by T.
- [ ] **Step 2:** Run `python tests/test_features.py` and `python tests/test_dataset.py`. Expected: the 5 new tests FAIL; the others PASS.
- [ ] **Step 3: Implement.**
  - **features.py:**
    - a `_get(d, *keys)` helper that returns `None` through any non-dict level;
    - `_nonneg(x)` gives `None` for negatives, used for mc/fdv/liq/h1_vol;
    - `m5_txns` goes through `_f` on both parts;
    - the sniper filter becomes `x[0] < t0 + SNIPER_S`;
    - `has_image = int(bool(p["img"]))` when `img` is a bool, else `None`.
  - **dataset.py:**
    - `_slim` also keeps `img`, `px` and `pxn`;
    - `label_for` returns `("grade_failed", …)` instead of `pending` for a candidate once `now > created + (GRADE_GIVE_UP_H + 2) * 3600`;
    - money columns come from the grade row (`entry`, `p24`) and the coin (`migrated`);
    - M11: one `day → mints` map built once; the runner pass loads only the days its runners launched (+1).
  - **HYPOTHESES.md:** add `has_image` to H11, with the date 16 Oct, marked "registered before results"; add `grade_failed` to the left-out list.
- [ ] **Step 4:** Run `python tests/run_all.py`. Expected: ALL PASSED.
- [ ] **Step 5:** Commit: "Stage 2b: dataset polish (review minors M2, M7-M11) + money-test columns".

### Task 2: Honest timing (review minors M3, M4)

**Files:** Modify `tracker/context.py` and `tracker/dataset.py`. Test `tests/test_context.py` and `tests/test_dataset.py`.

**Interfaces:**
- Produces:
  - `Context.add_runner(created, wallets, creator=None, visible_at=None)`: visible at `visible_at` if given, else `created + PROVEN_DELAY_S`;
  - `Context.add_trades(mint, trades, seen_at=None)`: `seen_at` is a list parallel to `trades`; each trade enters the bot window at `max(ts, seen_at[i])`;
  - `dataset.grade_times(data_dir) -> dict[mint, float]`: the earliest `fetched` of each mint's `interval == "5m"` row in `candles/*.jsonl.gz` (the grade is written right after that download);
  - `dataset.seen_times(trades, fetches) -> list[float]`: for each trade, the first download time ≥ its ts.

- [ ] **Step 1: Failing tests.**
  - `test_runner_visible_at_real_grade_time` (context): `add_runner(T, {11}, "R", visible_at=T + 40*3600)`. Then `at(coin at T + 30 h)` has no proven wallets, and `at(coin at T + 41 h)` has `proven_wallets == {11}` and `creator_runners == 1`.
  - `test_trades_enter_bot_window_when_downloaded` (context): 5 coins' trades by wallet 9 at T−1000…T−996 with `seen_at = T + 500` give `9 not in at(coin T)["bot_wallets"]`, and `9 in at(coin at T + 600)["bot_wallets"]`.
  - `test_grade_and_seen_times` (dataset):
    - a candles file with rows `{"mint": m, "interval": "1m", "fetched": a}` and `{"mint": m, "interval": "5m", "fetched": b}` gives `grade_times == {m: b}`;
    - `seen_times([(100, …), (700, …)], [(640, True, 10, "busy"), (3640, True, 60, "busy")]) == [640, 3640]`.
- [ ] **Step 2:** Run the two test files. Expected: the 3 new tests FAIL.
- [ ] **Step 3: Implement.** The builder passes `visible_at = grade_times.get(m, created + GRADE_GIVE_UP_H * 3600)`. A runner with no candle row becomes visible only at the give-up time, the conservative choice. The builder also passes `seen_at = seen_times(trades, fetches)` to `add_trades`. A trade with no later download is never shown.
- [ ] **Step 4:** Run `python tests/run_all.py`. Expected: ALL PASSED.
- [ ] **Step 5:** Commit: "Stage 2b: runners and trades enter the context when they were really known (M3, M4)".

### Task 3: Made-up coins (`tracker/synth.py`)

**Files:** Create `tracker/synth.py`. Test `tests/test_synth.py`.

**Interfaces:**
- Consumes `tracker.dataset.COLUMNS`, `CLUE_COLUMNS` and `TRADE_V2_FROM`.
- Produces `make_rows(seed=0, days=10, per_day=1500, start=TRADE_V2_FROM, plants=PLANTS) -> pandas.DataFrame`:
  - columns exactly `COLUMNS`; 3 rows per coin (moments 2, 5, 10);
  - 5% of coins have `meta_era="v1"`;
  - ~20% `busy_by_t=1`, where trade clues are present (`meta_trades_ok=1`, except 2% capped with `meta_trades_ok=0` and NaN trade clues); outside the trade group, trade clues are NaN;
  - weights: early fakes are 60% of the trade group, 10% of them weight 10 and the rest weight 0; everyone else weight 1;
  - labels: `graded` when the coin is a runner or `busy_by_t` at any moment, else `assumed_no`; then at random 3% `pending`, 2% `unlabeled`, 1% `not_new`, 2% `instant`;
  - base runner chance 1/350, ×5 inside the trade group;
  - runners have `peak_x ≥ 10`, `mins_to_10x`, `meta_p24_x` in [0.5, 30]; non-runners have `peak_x` < 10 and `meta_p24_x` in [0, 3];
  - `meta_entry_sol` ~ 3e-8 to 3e-7; `meta_sol_usd = 150`.
- `PLANTS = {"steady": ("trades_per_sol", "low", 20.0, "all", 0.05), "fading": ("n_buyers", "high", 20.0, "learn", 0.05)}`: a trade-group row in the top 5% of the clue's planted direction gets its runner chance × the factor, in every period ("all") or only in the first 60% of launch time ("learn").
- Also: `write(df, path)` (csv.gz).

- [ ] **Step 1: Failing tests.**
  - `test_shape_and_determinism`: `list(df.columns) == COLUMNS`; same seed gives an equal frame; a different seed doesn't.
  - `test_trade_clues_only_in_trade_group`: rows with `busy_by_t == 0` have all-NaN `TRADE_KEYS`; rows with `meta_trades_ok == 1` have non-NaN `n_trades`.
  - `test_planted_steady_signal`: over all periods, the weighted runner rate among the bottom-5% `trades_per_sol` rows of the trade group is ≥ 5× the group's rate.
  - `test_planted_fading_signal`: the top-5% `n_buyers` lift is ≥ 5× in the first 60% of launch time and < 2× after it.
- [ ] **Step 2:** Run `python tests/test_synth.py`. Expected: FAIL (`No module named tracker.synth`).
- [ ] **Step 3:** Implement with `numpy.random.default_rng(seed)`. Clue values come from simple distributions: lognormal for SOL and time, Poisson for counts, beta for shares. The plant is applied to the latent runner chance before the runner draw.
- [ ] **Step 4:** Run `python tests/test_synth.py`, then `python tests/run_all.py`. Expected: PASS; ALL PASSED.
- [ ] **Step 5:** Commit: "Stage 2b: made-up coins with planted patterns for testing the tester".

### Task 4: Paper money test (`tracker/money.py`)

**Files:** Create `tracker/money.py`; modify `research/HYPOTHESES.md`. Test `tests/test_money.py`.

**Interfaces:**
- Produces:
  - `FEES_CHECKED`, `CURVE_FEE = 0.0125`, `PUMPSWAP_TIERS` (copied, with the date line), `NETWORK_SOL = 0.0002`;
  - `pool_at(kind, price) -> (x, y)`, where kind is `"c"` (curve) or `"a"` (PumpSwap);
  - `buy_tokens(kind, price, sol_spend) -> tokens`;
  - `sell_sol(kind, price, tokens) -> sol`;
  - `paper_trade(row, usd=50.0) -> dict(pnl_usd, exit, cost_sol)`.
  - `row` is a dataset row: `label_status`, `runner`, `moment`, `mins_to_10x`, `meta_entry_sol`, `meta_p24_x`, `meta_migrated_s`, `meta_sol_usd`.
  - The pool kind is `"a"` when `meta_migrated_s` ≤ the trade's seconds after launch (buy at 60·T + 60, the 10x sell at 60·T + 60·mins_to_10x, the 24 h sell at 60·T + 86400), else `"c"`.
  - `exit` is one of `"10x"`, `"24h"`, `"total_loss"`.

- [ ] **Step 1: Failing tests.**
  - `test_curve_matches_real_trade`: `pool_at("c", 30/1.073e9)` gives (30, 1.073e9) within 1e-6 relative. With the fee removed, 3 SOL net in gives 97,545,454.545 tokens (`abs(t - 97545454.545) < 0.01`).
  - `test_fee_tiers`: the PumpSwap fee at a market cap of 419 SOL is 0.0125, at 420 SOL 0.012, and at 98,240 SOL 0.003.
  - `test_runner_exits_at_10x`: a graded runner (T=2, entry 3e-8, never migrated, $50 at $150/SOL) has `exit == "10x"` and pnl in (300, 450).
  - `test_loser_exits_at_p24`: p24 = 0.5 gives `exit == "24h"` and pnl in (−27, −24).
  - `test_assumed_no_is_total_loss`: `exit == "total_loss"` and `pnl == -50.0`; the same when `meta_p24_x` is NaN.
  - `test_graduated_uses_pumpswap`: the same runner with `meta_migrated_s = 0` uses the "a" fee tier, so its pnl differs from the curve case.
- [ ] **Step 2:** Run `python tests/test_money.py`. Expected: FAIL (`No module named tracker.money`).
- [ ] **Step 3:** Implement with constant-product maths.
  - **Buy:** the fee is paid on top (`net = spend / (1 + fee)`); the network cost is added; the fee tier comes from the market cap = price × 1e9.
  - **Sell:** gross SOL out, minus the fee, minus the network cost.
  - **pnl_usd** = (sol back − sol spent) × `meta_sol_usd`.
  - **HYPOTHESES.md:** register these money rules under "The bar".
- [ ] **Step 4:** Run `python tests/test_money.py`, then `python tests/run_all.py`. Expected: PASS; ALL PASSED.
- [ ] **Step 5:** Commit: "Stage 2b: paper money test (pump.fun pool maths, dated fees)".

### Task 5: Rows that count and the time split (`tracker/lab.py`, part 1)

**Files:** Create `tracker/lab.py`. Test `tests/test_lab.py`.

**Interfaces:**
- Consumes `tracker.synth.make_rows`.
- Produces:
  - `counted(df) -> DataFrame` (the Global Constraints filter);
  - `cuts(df, split=SPLIT) -> dict(learn=(t0, t1), checkA=(t1, t2), checkB=(t2, t3))`: launch times, end-exclusive, with the last end = max created + 1;
  - `period(df, cut) -> DataFrame`;
  - `group(df, name)`: name `"trade"` → `busy_by_t == 1`; `"all"` → everything;
  - `base_rate(df) -> float | None`: Σ weight·runner / Σ weight; `None` when Σ weight == 0.
  - `MIN_LEARN_DAYS = 7`.
  - `span_days(df) -> float` over the counted rows.

- [ ] **Step 1: Failing tests.**
  - `test_counted_filter`: none of the v1, `pending`, `unlabeled`, weight-0 or `not_new` rows survive; graded and assumed_no v2 rows with weight ≥ 1 do.
  - `test_cuts_split_by_launch_time`: on synth `days=10`, learn covers 6.0 days ± 1 min, A and B 2.0 days each; the periods don't overlap and their union is all counted rows.
  - `test_base_rate_weighted`: rows (w=10, runner 1) and (w=1, runner 0) ×10 give `base_rate == 0.5`.
- [ ] **Step 2:** Run `python tests/test_lab.py`. Expected: FAIL (no module).
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `python tests/test_lab.py`, then `python tests/run_all.py`. Expected: PASS; ALL PASSED.
- [ ] **Step 5:** Commit: "Stage 2b: lab rows that count and the learn / check A / check B split".

### Task 6: Ideas, thresholds, metrics and the bar (`tracker/lab.py`, part 2)

**Files:** Modify `tracker/lab.py` and `research/HYPOTHESES.md`. Test `tests/test_lab.py`.

**Interfaces:**
- Consumes `counted`, `period`, `group` and `base_rate` (Task 5), and `money.paper_trade` (Task 4).
- Produces:
  - **`Idea(id, clue, kind, group)`**, where kind is one of:
    - `"low"` / `"high"` (rank);
    - `"eq0"` / `"eq1"` (alert when the clue == 0 / == 1);
    - `"ge1"` (alert when ≥ 1);
    - `"avoid"` (reported, never alerts).
  - **`IDEAS`** (registered verbatim in HYPOTHESES.md):
    - H1 `trades_per_sol` low;
    - H2a `secs_to_sol10` low; H2b `secs_to_sol20` low;
    - H3 `n_buyers` high;
    - H4a `net_sol_last1m` high; H4b `net_sol_last3m` high;
    - H5 `top10_share` low;
    - H6 `creator_sold` eq0;
    - H7a `snipers_2s` low; H7b `sniper_sol_share` low;
    - H8 `bot_trade_share` low;
    - H9 `proven_buyers` ge1;
    - H1-H9 all use group "trade".
    - H10a `same_name_1h` eq0; H10b `same_name_6h` eq0;
    - H11a `socials` ge1; H11b `has_web` eq1; H11c `has_image` eq1;
    - H12a `creator_graduated` ge1; H12b `creator_runners` ge1; H12c `creator_launches` avoid (registered as "≥ 5 launches and none graduated");
    - H10-H12 all use group "all".
  - **`CUTOFFS = (0.01, 0.001, 0.05)`**: rank kinds give one try per cutoff; other kinds give one try.
  - **`fit_threshold(rows, idea, pct) -> float | None`**: the weighted quantile over rows with a non-NaN clue, so that the weighted share at or beyond it is ≥ pct; `None` if no non-NaN rows.
  - **`alert_mask(rows, idea, thr) -> Series[bool]`**: NaN never alerts.
  - **`metrics(rows, mask) -> dict`** with:
    - `alerts_raw`, `alerts_w`, `runners_w`, `runners_raw`;
    - `hit` (runners_w / alerts_w or `None`), `base` (base_rate of rows), `share` (alerts_w / Σ w);
    - `pnl_usd` (Σ w·pnl), `lottery` (bool).
  - **`passes(mA, mB) -> bool`**, per the Global Constraints.
  - **`verdict(mA, mB) -> str`**: `"pass"`; `"too few alerts"` when the only rule broken is `alerts_raw < 30`; else `"fail"`.

- [ ] **Step 1: Failing tests.**
  - `test_threshold_weighted_quantile`: 100 rows with clue 1..100, all weight 1, kind "high", pct 0.05 give thr 96; with row 100 at weight 10 (10/109 ≥ 5%), thr is 100.
  - `test_ties_report_true_share`: 1,000 rows where 900 have `snipers_2s == 0`, kind "low", pct 0.01 give thr 0, `metrics(...)["share"] >= 0.9`, and the same output twice.
  - `test_all_missing_clue_reports_no_data`: an all-NaN clue gives `fit_threshold(...) is None`, and the try's line says `"no data"` and `passes` is False.
  - `test_empty_period_fails_cleanly`: `metrics(empty_df, empty_mask)` gives `alerts_raw == 0`, `hit is None`, `pnl_usd == 0`, and `passes(m, m)` is False.
  - `test_one_heavy_runner_is_lottery`: 30 alerts, weight 1 except one weight-10 runner, give `hit >= 0.05` and `lottery` True.
  - `test_bar_rules`: `passes` is False at `alerts_raw == 29`, False at hit 0.049, False at pnl −0.01, and True at (30, 0.05, 0.0) on both periods. `verdict` gives "too few alerts" at 29 alerts with a good hit rate and pnl, and "fail" at hit 0.049.
- [ ] **Step 2:** Run `python tests/test_lab.py`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement. Lottery: if total pnl > 0, sort the per-row (w·pnl) contributions in descending order; lottery = sum of the top 2 > 0.5 × total; else False. HYPOTHESES.md gets the exact try list (ideas × moments × cutoffs). Every try is reported.
- [ ] **Step 4:** Run `python tests/test_lab.py`, then `python tests/run_all.py`. Expected: PASS; ALL PASSED.
- [ ] **Step 5:** Commit: "Stage 2b: registered ideas, weighted thresholds, metrics, the bar and the lottery flag".

### Task 7: The combined models (H13)

**Files:** Modify `tracker/lab.py`. Test `tests/test_lab.py`.

**Interfaces:**
- Consumes Task 6 and `tracker.dataset.CLUE_COLUMNS`.
- Produces:
  - **`fit_models(learn_rows) -> dict[str, model | str]`**:
    - trains on the trade group with `meta_trades_ok == 1` only;
    - features = `CLUE_COLUMNS`; `sample_weight = meta_weight`;
    - `"lr"` = Pipeline(SimpleImputer(median, add_indicator=True), StandardScaler, LogisticRegression(max_iter=2000));
    - `"gb"` = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, l2_regularization=1.0, random_state=0);
    - a model that can't train becomes the string `"not trainable: <reason>"`.
  - **`model_scores(model, rows) -> Series`**: the runner probability; NaN for rows outside that set (never alerted).
  - **`pick_on_a(mA_lr, mA_gb) -> "lr" | "gb"`**: higher `hit` first, then higher `pnl_usd`, then "lr".

- [ ] **Step 1: Failing tests.**
  - `test_models_find_planted_signal`: on synth (seed 1, `days=12`, `per_day=6000`), each model trained on the learn period has a check-A top-5% weighted hit rate ≥ 3× the group base rate.
  - `test_single_class_not_trainable`: learn rows with zero runners give both entries as strings starting with "not trainable".
  - `test_models_never_see_missing_trade_clue_rows`: capped rows (`meta_trades_ok == 0`) get NaN scores.
- [ ] **Step 2:** Run `python tests/test_lab.py`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement. No tuning on check periods; the hyperparameters above are fixed.
- [ ] **Step 4:** Run `python tests/test_lab.py`, then `python tests/run_all.py`. Expected: PASS; ALL PASSED.
- [ ] **Step 5:** Commit: "Stage 2b: combined models (H13) trained on the learn period only".

### Task 8: Freeze, check, guards, report, `past_alerts.csv`, CLI

**Files:** Modify `tracker/lab.py`, `research/HYPOTHESES.md`, `PROGRESS.md`. Test `tests/test_lab.py`.

**Interfaces:**
- Consumes Tasks 3-7.
- Produces:
  - **`learn(dataset_path, lab_dir, synthetic=False) -> freeze_id`**:
    - refuses real data (`synthetic=False`) when `span_days(counted) < MIN_LEARN_DAYS`;
    - drops check rows first;
    - fits every try's threshold and the H13 models per moment;
    - writes `lab_dir/<freeze_id>/freeze.json` with:
      - `cuts`, `tries` (id, idea, moment, cutoff, threshold or "no data" / "not trainable");
      - `dataset_sha256`, `clue_code_sha256` (features.py + context.py + dataset.py) and `git_commit`;
      - `created` and `synthetic`;
    - writes models with `joblib` and `learn_report.md` (learn-period metrics only);
    - appends to `lab_dir/lab_log.jsonl`.
  - **`check(lab_dir, freeze_id) -> dict`**:
    - verifies the hashes, else raises `FreezeMismatch` with a plain message;
    - scores check A for all tries;
    - H13 is carried to B per `pick_on_a`; scores check B;
    - applies `passes` and the lottery flag;
    - writes `report.md` and `past_alerts.csv`;
    - logs the check (the report shows how many freezes were checked before this one).
  - **`past_alerts.csv`** has the columns `mint, moment_min, alert_ts, score, above_bar, tracker_period, model_version`:
    - one row per counted row of each try that passed the bar, in all three periods;
    - `score` is oriented so higher means stronger (negated for "low"; 1/0 for eq/ge kinds);
    - `above_bar` = alerted;
    - `model_version = "<freeze_id>:<try_id>"`;
    - header only if no try passed.
  - **CLI:** `python -m tracker.lab learn [--dataset PATH]` (default: a fresh full build via `tracker.dataset`, never a `--from` build, per M5), `python -m tracker.lab check --freeze ID`, and `python -m tracker.lab demo` (a synthetic end-to-end run into `data/lab/synthetic/`).

- [ ] **Step 1: Failing tests (all on synth into a temp dir).**
  - `test_demo_end_to_end`: `learn` + `check` on synth (seed 3, `days=12`, `per_day=6000`) give:
    - try `H1@T2/5%` passes with `lottery` False (at this size the 1% cut may have < 30 alerts per check period; not asserted);
    - every `H3` try fails (the fading plant);
    - `past_alerts.csv` holds the expected columns and only passing tries.
  - `test_learn_never_reads_check_rows`: scrambling `runner` in the check rows leaves `freeze.json` (minus `created`, `dataset_sha256`) byte-identical.
  - `test_check_refuses_without_or_after_change`: an unknown freeze id raises; editing the dataset file after the freeze raises `FreezeMismatch`; a changed `clue_code_sha256` raises `FreezeMismatch`.
  - `test_real_data_guard`: a real-mode `learn` on 5 days of synth rows raises `NotEnoughData` naming 7 days.
  - `test_looks_are_logged`: two checks of two freezes give a second report saying "freezes checked before this one: 1".
- [ ] **Step 2:** Run `python tests/test_lab.py`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement. The report is plain language (for the owner):
  - one table per moment: try, alerts, runners, hit rate vs base rate, paper $, lottery, pass;
  - every try listed, the number of tries stated, the "no data" / "not trainable" lines kept.
  - **HYPOTHESES.md:** register the freeze/check procedure and the 7-day guard.
  - **PROGRESS.md:** stage 2b tester done; how to run on 23 Oct.
- [ ] **Step 4:** Run `python tests/test_lab.py`, then `python tests/run_all.py`, then `python -m tracker.lab demo`. Expected: PASS; ALL PASSED; the demo prints a report path and "H1@T2/5%: PASS".
- [ ] **Step 5:** Commit: "Stage 2b: freeze / check with no-peek guards, report, past_alerts.csv, CLI (made-up coins only)".

## Not in this plan (rulings for the ledger)
- **M6** (a snapshot's `ts` is stamped before the HTTP call) is a stage-1 tracker change that needs a restart. It goes into the stage-3 plan with the other tracker changes.
- Live alerts, the Candle card, the alerts table and the paid feed belong to stage 3.
- The freeze is stored in `data/lab/<freeze_id>/` instead of `tracker.db` (spec §9), so the lab never writes the
  live tracker's database. Stage 3 copies the frozen model, bar and versions into `tracker.db` when live alerts start.
- **Expected on ~23 Oct** (from the 15-16 Oct counts: ~1,200 coins a day busy by T=2, ~40% of trade-group rows counted
  raw): a check period of ~1.5 days gives the 1% cut only ~10-15 raw alerts, below the 30 the bar needs; the 5% cut
  reaches ~60. The report must say plainly "too few alerts -- wait for more days", not "the idea failed".
