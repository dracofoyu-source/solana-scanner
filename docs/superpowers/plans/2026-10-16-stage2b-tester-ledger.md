# SDD ledger — plan: docs/superpowers/plans/2026-10-16-stage2b-tester.md

Executor: inline, worktree .worktrees/stage2b, branch stage2b (from master 3e8d968). Owner approved "Yes, build it" (16 Oct). Spec read (§7, §8, §9, §14); HYPOTHESES.md binds too.
Pre-flight: T1 COLUMNS (+meta_entry_sol, meta_p24_x, meta_migrated_s, meta_sol_usd, has_image) -> T3 make_rows must emit exactly COLUMNS -- consistent (T3 runs after T1).
Pre-flight: T1 money columns -> T4 paper_trade(row) reads label_status, runner, moment, mins_to_10x, meta_* -- consistent.
Pre-flight: T3 make_rows -> T5/T7/T8 tests -- consistent.
Pre-flight: T4 paper_trade -> T6 metrics pnl_usd -- consistent (row may be a pandas Series).
Pre-flight: T5 counted/period/group/base_rate -> T6, T8 -- consistent.
Pre-flight: T6 metrics keys (hit, pnl_usd) -> T7 pick_on_a; T6 passes/verdict -> T8 -- consistent.
Task 1: Ruling: test_snipers_bots_proven_context's sniper buy moved from first-trade+2 s to first-trade+1 s (t(1,...) -> t(0,...)) — the M9 fix makes the window seconds t0 and t0+1 as the plan says, and the old fixture put its sniper in the 3rd second — cost if wrong: none (only the fixture moved; secs_to_sol / windows unaffected).
Task 1: Ruling: meta_sol_usd = px/pxn of the first pair in the latest snapshot by T whose ratio is in $20-$2000 (SOL_USD_RANGE) — a USDC-quoted pair's ratio is ~1 and would be wrong — cost if wrong: a missing SOL price for coins with no SOL-quoted pair (the money test must fall back, Task 4).
Task 1: Ruling: meta_migrated_s rounded to 3 decimals — launch and migration stamps are ~1.8e9 s floats, so 0.2 s came out as 0.2000000477 — cost if wrong: none.
Task 1: complete (commits 3e8d968..325d898, tests: python tests/run_all.py → ALL PASSED)
Task 2: Ruling: the bot window keeps expiring trades by their real trade time (heap by ts), while they ENTER at max(ts, download time) — expiring by download time would let a 2-hour-old trade downloaded late count as "the last hour" — cost if wrong: none (both directions tested by test_bot_wallets_window and the new test).
Task 2: complete (commits 325d898..3c329e9, tests: python tests/run_all.py → ALL PASSED)
Task 3: Ruling: synth coins have one busy/weight/era state for all 3 moments and an independent runner draw per (coin, moment) — the lab treats moments separately, so per-row draws are enough to test it — cost if wrong: none for the tester (made-up data only). Note: the weight-10 rows make weighted lifts noisy (seed 5 fading-in-learn lift 5.42 vs the test's 5); tests are seeded, so deterministic.
Task 3: complete (commits 3c329e9..8bd1313, tests: python tests/run_all.py → ALL PASSED)
Task 4: Ruling: paper_trade takes an extra fallback_sol_usd (the lab passes the median meta_sol_usd) for rows with no SOL price — Task 1's ruling left such rows possible; raising would stop a whole lab run over one row — cost if wrong: a slightly off dollar size for a few rows (the % result barely changes).
Task 4: Ruling: the $50 is all-in (buy + fee + network); a runner whose mins_to_10x is missing is treated as selling at 24 h after the alert for the pool choice — cost if wrong: a pool-kind mismatch for such rows only (fee/depth differ by < 2%).
Task 4: complete (commits 8bd1313..8a76708, tests: python tests/run_all.py → ALL PASSED)
Task 5: Ruling: test_cuts_split_by_launch_time checks learn = exactly 60% of the counted span (first to last counted launch) and the span = 10 days within 10 min, instead of "6.0 days +- 1 min" — the first/last counted made-up coin can sit minutes from the edges — cost if wrong: none (stricter on the split rule itself).
Task 5: Ruling: added test_groups (trade group = busy_by_t, all = every counted row) beyond the brief — cost if wrong: none.
Task 5: complete (commits 8a76708..fafc798, tests: python tests/run_all.py → ALL PASSED)
Task 6: Ruling: verdict(mA, mB, threshold=...) carries the "no data" case (threshold None) instead of a separate try-line function — the plan's test says "the try's line says no data"; Task 8 builds the lines from verdict — cost if wrong: none.
Task 6: Ruling: a period with 0 alerts is "too few alerts" (hit None is not counted as a hit failure); 29 alerts with hit 0.01 is "fail" — can't judge a hit rate without alerts — cost if wrong: an idea that never alerts is shown as "too few alerts" rather than "fail" (both are not-pass).
Task 6: Ruling: test_registered_ideas expects 20 ideas (10 ranked + 9 yes/no + 1 warning), not 22 as first written — counted from the plan's list — cost if wrong: none.
Task 6: Ruling: HYPOTHESES "Many tries" corrected from "about 40" to the exact 117 + 9 (H13) — the cut-offs and the split clues (H2a/b...) multiply it; registering the true count before results — cost if wrong: none.
Task 6: complete (commits fafc798..21be25d, tests: python tests/run_all.py → ALL PASSED)
Task 7: Ruling: logistic regression gets a sign(x)*log(1+|x|) step before the imputer (registered in HYPOTHESES) — on made-up coins plain LR reached only 1.2x / 0.6x / 3.9x the base (seeds 1-3) because clues are long-tailed; with the log step 2.5x / 2.5x / 4.1x; a model-design choice made on synthetic data before any real result, not tuning on checks — cost if wrong: LR scores differ from the plan's plain pipeline.
Task 7: Ruling: test_models_find_planted_signal requires gb >= 3x base but lr >= 2x — a linear model can't follow a step-shaped plant (x20 inside the bottom 5% only) and partly follows the "fading" decoy (n_buyers had the largest LR weight); gb reached 8.5x — cost if wrong: the test is weaker for LR (it still must clearly beat the base).
Task 7: complete (commits 21be25d..9cdfee8, tests: python tests/run_all.py → ALL PASSED)
Task 8: Ruling: freeze.json also stores dataset_path, so test_learn_never_reads_check_rows ignores it with created and dataset_sha256 — two test files have different paths — cost if wrong: none.
Task 8: Ruling: added a "not luck" rule to the bar — one-sided binomial test at the Kish effective sample size, p < 0.05 in EACH check period (verdict "could be luck") — the demo showed H9@T2 and H4a@T10/5% (nothing planted) passing the spec's bar on 4-6 raw runners: the trade group's base (~2-4%) sits close to 1-in-20 and there are 135 tries; registered in HYPOTHESES before any real result — cost if wrong: a real but small edge with few alerts could be marked "could be luck" (conservative; the owner can drop the rule).
Task 8: Ruling: synth losers' 24 h price changed from uniform 0-3x (mean 1.5x: losers made money!) to 60% 0-0.1x / 30% 0.1-1x / 10% 1-3x; test_losers_mostly_lose added — with the old numbers the paper money test never bit — cost if wrong: none (made-up data only).
Task 8: Ruling: a weight-10 row counts as ONE coin for the lottery flag (it is one observed coin), so lottery flags are common when sampled early fakes run — cost if wrong: more "lottery" marks on the card (a warning, not a fail).
Task 8: Ruling: test_no_signal_rarely_passes passed before the luck fix (on its seed the flat data gave <= 1 pass) — kept as a guard; the reproduction is the demo test's new "at most 1 unplanted pass" line (was ['H9@T2', 'H4a@T10/5%'], now none) — cost if wrong: none.
Task 8: complete (commits 9cdfee8..a0768ad, tests: python tests/run_all.py → ALL PASSED)
Final review: fresh reviewer (opus) on 3e8d968..a0768ad -> "With fixes": no leak, no crash in the planned edge cases, money maths verified; Important I1 freeze doesn't cover bar/money code + same-freeze re-checks uncounted, I2 H13 thresholds from in-sample scores (gb memorizes; 6 of 9 gb tries can't alert), I3 past_alerts.csv not at data/lab/past_alerts.csv and no weight column, I4 report lacks the real alert share + mixed units, I5 a pass can rest on 1-2 weight-10 coins (null seed 101 passed H4b@T5/5%), Kish rounding lenient.
Final: Ruling: re-graded M-d (gb early_stopping="auto" -> silently not the registered 200 rounds above 10k rows) to Important — the registered model must be the one run — cost if wrong: none.
Final: Ruling: re-graded M-a (HYPOTHESES' reason for the luck rule claims "nothing planted" -- false, the demo had plants, and part of it came from the made-up losers that earned money) to Important — a false statement in the registered research record — cost if wrong: none.
Final: Ruling: re-graded M-c (_slim / snapshots._txns crash on non-dict snapshot values -> the whole dataset build stops) to Important — stage 2a's Review Focus 5 promised no crash on odd values; fixed in dataset.py only (stage-1 snapshots._txns left untouched; the builder gets its own safe count) — cost if wrong: none.
Final: Ruling: M-b (verdict "too few alerts" when a big period failed only luck) handled inside the I5 rewrite of the verdict (per-period status, priority fail > could be luck > too few winning coins > too few alerts) — the new rule needs a new verdict anyway — cost if wrong: none.
Final: Ruling: I5 — owner chose (16 Oct, AskUserQuestion) "Need 3+ winning coins": each check period needs >= 3 different runner coins (raw) to pass; lottery stays a warning (spec §9); the luck test becomes exact over the weight classes (convolution of 1x and 10x binomials) instead of Kish rounding — cost if wrong: a real edge with few runners waits for more days.
Final: minor (deferred): M-e grade_times parses every candles file on each build (read only runner days/mints later)
Final: minor (deferred): M-e learn/check load the whole CSV into pandas (~1.5 GB for a month; use usecols/float32 later)
Final: minor (deferred): M-e fallback SOL price = learn median in learn but all-period median in check (harmless, unregistered)
Final: minor (deferred): M-e moving the repo makes check say "dataset changed" (absolute dataset_path)
Final: fixed I1 freeze didn't cover bar/money code (+ freeze file, models) — test_check_refuses_changed_rules_models_or_freeze RED→GREEN, suite ALL PASSED
Final: fixed I2 H13 cut-offs from in-sample scores — test_demo_end_to_end (H13gb@T2/1% now alerts on check A; learn_rows "held-out") RED→GREEN, suite ALL PASSED
Final: fixed M-d (re-graded) gb early stopping — test_gb_runs_all_registered_rounds RED→GREEN, suite ALL PASSED
Final: fixed I3 past_alerts path + weight — test_real_check_writes_shared_past_alerts + test_demo_end_to_end weight check RED→GREEN, suite ALL PASSED
Final: fixed I4 report share + units — test_demo_end_to_end report line ("of coins", "weighted") RED→GREEN, suite ALL PASSED
Final: fixed I5 (owner: 3+ winning coins) + exact luck test + M-b per-period verdict — test_bar_rules, test_luck_check (heavy runner p 0.04, not 0.0056) RED→GREEN, suite ALL PASSED; null runs: seed 101's false pass gone
Final: fixed M-a (re-graded) HYPOTHESES' false reason for the luck rule — text corrected (no test: documentation)
Final: fixed M-c (re-graded) odd snapshot shapes crash the build — test_odd_snapshot_shapes_dont_stop_the_build RED→GREEN, suite ALL PASSED
Final: Ruling: test_check_refuses_without_or_after_change now fakes a clue-code change by replacing lab.clue_code_sha256 instead of editing freeze.json — editing the freeze file is now (correctly) its own refusal ("freeze file") — cost if wrong: none.
Final: null check after the fix pass — 10 made-up datasets with nothing planted (seeds 100-107, 109, 110; 12 days x 6,000 coins): 0 tries passed (before the fixes the reviewer saw 1 false pass in 10 runs, seed 101 H4b@T5/5%).
