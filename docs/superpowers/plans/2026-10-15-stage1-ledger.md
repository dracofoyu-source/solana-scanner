# SDD ledger — plan: docs/superpowers/plans/2026-10-15-stage1-data-foundation.md

Executor: inline (executing-plans), worktree .worktrees/stage1, branch stage1 (from master 507500b).
Spec: docs/superpowers/specs/2026-10-15-solana-runner-tracker-design.md (read).

## Pre-flight (shared interfaces)
| Producer -> consumer | What | Finding |
|---|---|---|
| T3 Store -> T4..T9 | add_coin, coin, update_coin, mark_migrated, schedule, take_due, peek_due, finish, skip_rest, requeue_queued, wallet_ids, *_candles1m, put_grade, add_pair, add_gap, meta_*, append, flush, close, disk_ok, prune | all defined in T3; consistent |
| T4 schedule_coin -> T5 tests, T9 importer | T9 needs "only grade rows" | Ruling P1 |
| T6 Job/JobQueue -> T8 | priority, due, seq, kind, fn, deadline, on_drop | consistent |
| T6 trade_job, T7 grade*_job -> T8 | (store, http, mint[, age_min]) | consistent; audit job has no named function -> Ruling P2 |
| T2 Http -> T5, T6, T7, T8 | one Http shared by several threads? | Ruling P3 |
| T8 smoke run -> T10 side-by-side | T8 runs from the worktree; T10 must run from the main checkout after merge | Ruling P4 |

Ruling P1: add `kinds` parameter: `schedule_coin(store, coin, kinds=("dex","trades","grade1m","grade5m"))`; importer passes ("grade1m","grade5m") — keeps one scheduling function — cost if wrong: one extra helper.
Ruling P2: add `audit_job(store, http, mint) -> None` in grader.py (5m candles, grades with audit=1, coarse=1) — T8 needs a callable — cost if wrong: rename.
Ruling P3: requests.Session isn't guaranteed thread-safe: each worker thread gets its own `Http` instance, all sharing the same TokenBucket objects (one bucket per host) — limits stay global — cost if wrong: none functional.
Ruling P4: `config.DATA_DIR` = env `TRACKER_DATA` or ROOT/data/v1. Task 8 smoke test runs from the worktree with TRACKER_DATA in the scratchpad, then is stopped (not left running). Task 10 runs after the final review and the merge, from the main checkout — avoids a 24 h run writing into a worktree that gets removed — cost if wrong: Task 10 starts a few hours later.
Task 1: complete (commits 507500b..d48063b, tests: python tests/run_all.py → ALL PASSED)
Task 2: complete (commits d48063b..d0c2bc1, tests: python tests/run_all.py → ALL PASSED)
Task 3: complete (commits d0c2bc1..ec04b6d, tests: python tests/run_all.py → ALL PASSED)
Task 4: Ruling: the spike stored create events without txType; fixture gets "txType":"create" back (real PumpPortal creates carry it, seen in the 14 Oct probe) — parse_event keys on txType — cost if wrong: creates without txType would be logged as "other" (visible in the events file).
Task 4: complete (commits ec04b6d..bdd1c04, tests: python tests/run_all.py → ALL PASSED)
Task 5: Ruling: test_overdue_after_sleep uses a failing fake (status 0) instead of 200 [] — an empty list is a successful "not listed" answer (state 2); only a failure exercises the drop-after-600 s path the test names — cost if wrong: none. Late snapshots keep their real ts; the lab must use ts - created as the true age.
Task 5: complete (commits bdd1c04..e81dd2c, tests: python tests/run_all.py → ALL PASSED)
Task 6: Ruling: trade_job saves nothing when a page fails midway (complete=False and pages < TRADE_MAX_PAGES) and drops the checkpoint (state 4) — otherwise last_slot would jump past trades never fetched, losing them for good; the next fetch resumes from the old last_slot — test_trade_job_error_midway_saves_nothing RED->GREEN — cost if wrong: one extra re-fetch after an error.
Task 6: complete (commits e81dd2c..aba248f, tests: python tests/run_all.py → ALL PASSED)
Task 7: Ruling: grade() treats 1m candles as the truth when present (alertable = a 1m candle at or before T); 5m only when no 1m exists (coarse=1). Failed 1m fetch -> checkpoint 4 and the 24.5 h job grades coarse. Added tests test_not_runner, test_parse_candles, test_grade1m_job_caches_candles, test_grade1m_job_skips_non_candidate, test_audit_mints_and_job beyond the brief (audit_job per Ruling P2) — cost if wrong: none.
Task 7: complete (commits aba248f..33fc7bf, tests: python tests/run_all.py → ALL PASSED)
Task 8: smoke test found 3 real bugs + 2 tuning issues (all fixed test-first):
Task 8: Ruling: slotIndexId is sometimes 26 digits (coin XsoCS1Tf...) -> int overflowed SQLite (every trades job on such coins crashed). Order key = first 18 digits (slot 12 + tx index 6) via trades.slot_key — fits int64, same order in both formats — tests test_slot_key_handles_both_id_formats, test_save_trades_with_26_digit_ids RED->GREEN — cost if wrong: trades in the same tx share a key (all fetched together, so no loss).
Task 8: Ruling: pump.fun names PumpSwap "pump_amm" (underscore); program_code maps pump_amm/pump-amm -> "a" — test_program_codes — cost if wrong: none.
Task 8: Ruling: a crashed job now calls on_drop (checkpoint state 4) and logs coin args + file:line; before, its checkpoint stayed "queued" until restart — test_worker_crash_drops_checkpoint_and_names_the_coin — cost if wrong: none.
Task 8: Ruling: TRADE_GATE_M5_TXNS 10 -> 30. With 10, ~47% of coins passed at 3 min and the queue needed ~2x pump.fun's budget (213 queued, 45 expired in 7 min). Spike data (6,528 coins): all 11 runners had >= 35 trades/5 min at 3 min; gate 30 keeps 11/11 and passes 31.5%. A skipped early fetch loses nothing (the next fetch pages back to the start) — test_gate_threshold_is_30 — cost if wrong: coins quiet at every fetch age get no trades (the spec's "gate misses" measurement in the lab will show it).
Task 8: Ruling: PUMP_BURST 3 -> 1 (strict 3 s spacing like the spike, which had 0 429s overnight; burst 3 drew a 429 twice) — cost if wrong: slightly slower start.
Task 8: Ruling: trade jobs ordered younger age first, then most recently due first (spec §5 "Younger coins first"; the plan's (priority, due) ordering ran oldest first, so fresh coins waited behind ones about to expire). Job field renamed due -> order — test_trades_younger_age_first_then_newest — cost if wrong: under overload the dropped fetches are the stale ones (recoverable by the next fetch).
Task 8: smoke test (TRACKER_DATA=scratchpad/tracker-smoke, Ruling P4): ws connected, no tracebacks, 109 coins/10 min, dex state 2, trades states 2/3/4, day files present, stop_tracker exits cleanly in ~12 s (x3), restart requeues. Final 10 min: 201 pump calls (20/min), 0 x 429; checkpoints due in window: 75 done, 199 skipped, 21 dropped (age 10), 102 queued — budget saturated at ~11 launches/min. Task 10 must report drops per age; if ages <= 15 min drop > 20%, revisit fetch ages or the paid shortlist feed with the owner. Tracker stopped, spike pause_trades removed.
Task 8: complete (commits 33fc7bf..c1dc96e, tests: python tests/run_all.py → ALL PASSED)
Task 9: Ruling: test fixtures are written into a temp dir by the test (readable JSON in the test) instead of committed binary .gz files under tests/fixtures/spike — same coverage — cost if wrong: none.
Task 9: Ruling: idempotency = per-file count of imported lines (meta imported_spike_files), so files that grew since a previous run import only their new lines; spike snapshots/trades are imported only for coins whose source is 'spike' (coins the live tracker also saw keep the tracker's own data — no double-counted trades); added test_late_import_skips_1m_grading — cost if wrong: overlap coins lack the spike's extra snapshots.
Task 9: dry run on a copy of the real spike data: 6,697 coins, 382 migrations, 53,743 snapshots, 1,186 trade rows, 79,432 wallets, 36 s, 38 MB.
Task 9: complete (commits c1dc96e..e5314fa, tests: python tests/run_all.py → ALL PASSED)
Final review: fresh reviewer (opus) on 507500b..e5314fa — "With fixes": C1, I1-I5, 13 minors, declined-to-judge list.
Final: Ruling: spec §2 (owner: "10x within 24 h after the alert") vs §8/plan (peak until 24 h after launch) — the owner's own definition wins: window = alert + 24 h; grade5m moves to 25.5 h so 5-min candles cover the 60-min moment's window — cost if wrong: grades run 1 h later.
Final: Ruling (re-grade): minors stay minors — each needs a rare event (40th-page failure, disk write error, force-kill mid-flush, malformed feed message, repeated migrate, restart churn, a second manual instance) and is recorded as complete:false / recoverable by a tolerant reader later.
Final: fixed C1 grading starvation/silent loss — test_grades_not_starved_by_trades, test_non_candidate_grades_finished_without_queue, test_status_shows_grade_backlog, test_grade5m_truncated_marks_incomplete RED->GREEN; test_sleep_backlog updated (non-candidates no longer queued), suite green.
Final: fixed I4 failed 24 h grade lost — test_grade5m_failure_retries_later, test_grade5m_gives_up_after_80h, test_grade5m_low_disk_still_grades RED->GREEN, suite green.
Final: fixed alert-window ruling — test_window_is_24h_after_alert RED->GREEN, suite green.
Final: fixed I1 sleep not recorded as a gap — test_sleep_jump_records_gap, test_reconnect_after_silence_records_gap RED->GREEN, suite green.
Final: fixed I2 stale pid/STOP — test_stop_file_flushes (pid removed), test_restart_removes_stale_stop RED->GREEN, suite green; scripts verified live: a stale pid pointing at the spike recorder left it running ("stale pid file removed"), leftover STOP no longer exits the tracker, second start refused, clean stop leaves no pid/STOP.
Final: fixed I3 wedge/worker death — test_take_due_recovers_after_failed_transaction, test_on_drop_error_does_not_kill_worker, test_dead_thread_is_revived RED->GREEN, suite green.
Final: fixed I5 snapshot backlog after sleep — test_overdue_after_sleep_stale_rows_dropped_without_calls, test_stale_dex_rows_dropped, test_backlog_newest_first, test_one_snapshot_per_mint_per_batch RED->GREEN; old after-sleep test now uses 24 h rows (still worth taking), suite green (79 tests).
Final: minor (deferred): page-cap vs failure on exactly the 40th page looks like the cap (39 pages saved, last_slot jumps) — rare; recorded complete:false.
Final: minor (deferred): Store.flush drops buffered lines if the gzip write raises (disk error).
Final: minor (deferred): a truncated gzip member (force-kill/power loss mid-flush) breaks Python's gzip reader for the rest of that day file — readers in stage 2 should read member-by-member and skip a bad one.
Final: minor (deferred): Feed.handle errors (malformed message / DB error) force a websocket reconnect instead of skipping one message.
Final: minor (deferred): a repeated migrate event overwrites coins.migrated with a later time (use COALESCE).
Final: minor (deferred): an exception mid-batch leaves the rest of a snapshot batch in state 1 until restart.
Final: minor (deferred): first prune only after 24 h of uptime -> fixed in passing? NO: last_prune now starts at 0 (prunes right after start) — done as part of the tick() refactor.
Final: minor (deferred): HTTP 403/5xx not counted; Retry-After has no upper cap.
Final: minor (deferred): weekly audit jobs are in memory only; last_audit set when queued.
Final: minor (deferred): no single-instance lock inside Python (start_tracker.ps1 checks, a manual second run doesn't).
Final: minor (deferred): importer saves its line counts only at the end (a crash midway double-counts trades_saved on rerun).
Final: minor (deferred): tracker.out grows during a run (rotated only at start).
Final: minor (deferred): feed thread not joined before the DB closes on STOP (a create in that millisecond window is lost).
Task 10: pending — runs after the merge from the main checkout (Ruling P4): 24 h+ side by side with the spike (spike trades paused), must also cover the first grade5m (25.5 h) and report drops per age + grade backlog.
