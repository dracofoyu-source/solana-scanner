# SDD ledger — plan: docs/superpowers/plans/2026-10-15-early-extension.md

Executor: inline, worktree .worktrees/ext, branch ext (from master 9f3fb6a). Spec: docs/superpowers/specs/2026-10-15-early-extension-addendum.md (read).
Pre-flight: T1 make_server -> T2 ApiThread (consistent); T1 coin_info fields -> T3 boxLines (field names must match: known, created, age_min, instant, graduated_at, peak_m5, trades_saved, snapshots, graded, grades[moment, runner, mins_to_10x, peak_x, p24]) — consistent.
Task 1: Ruling: "busy database -> 503" replaced by "database unavailable -> 503": an experiment showed WAL readers are never blocked by the writer, even inside an exclusive write transaction, so a busy DB cannot slow the API or the tracker; the sqlite3.Error -> 503 path is tested with a missing database instead — cost if wrong: none.
Task 1: complete (commits 9f3fb6a..931d028, tests: python tests/run_all.py → ALL PASSED)
Task 2: Ruling: the server subclass turns off SO_REUSEADDR and sets SO_EXCLUSIVEADDRUSE (Windows): http.server enables address reuse, which on Windows can let a second program bind a port already in use -- the "port taken" case would then go undetected or share the port — test_port_taken_tracker_keeps_running passes with WinError 10048 — cost if wrong: none.
Task 2: complete (commits 931d028..3451b6f, tests: python tests/run_all.py → ALL PASSED)
Task 3: Ruling: boxLines(resp) without a `now` argument (the API already returns age_min) — cost if wrong: none. Added statusLines(resp) + test for the pop-up text (not in the plan; same pattern). run_all.py uses `node --test --test-reporter=tap <files>` (passing the folder made Node treat it as a file; TAP avoids a Windows encoding glitch in the summary).
Task 3: content.js verified in the built-in browser with a harness page (fake chrome.runtime + fake URL): correct lines; a hostile coin name '<img onerror=...>' rendered as text, no element created, never executed; fold/unfold works; box removed on a non-coin page and shown again for a GMGN referral link (SPA navigation); position fixed, z-index max. Workspace .claude/launch.json was edited for the harness server and restored byte-for-byte.
Task 3: complete (commits 3451b6f..35b9902, tests: python tests/run_all.py → ALL PASSED)
Final review: fresh reviewer (opus) on 9f3fb6a..35b9902 -- "With fixes": 0 critical, 2 important, 12 minor; all 5 focus items hold (3 verified by running code).
Final: fixed I1 DNS rebinding (any Host accepted) -- Host must be 127.0.0.1:<port> or localhost:<port>, else 403 before any DB work -- test_foreign_host_header_refused RED->GREEN, suite green.
Final: fixed I2 snapshot count wrong after checkpoint pruning -- durable coins.snaps counter (+1 per snapshot; seeded from checkpoints when the column is added) -- test_snapshot_counter, test_new_snaps_column_seeded_from_checkpoints, test_snapshot_count_survives_pruning RED->GREEN, suite green.
Final: Ruling (re-grade): minors M1 (audited coins said "never traded"), M2 ("stayed quiet" for a graduated coin awaiting its grade), M5 (client disconnects wrote tracebacks to tracker.err -> false alarms in the hourly health check), M7 (after an extension update open tabs said "Tracker not running") re-graded to Important: each shows the owner wrong information -- fixed: test_audit_grades_shown_when_no_normal_grades, format "spot-check" + "not done yet" + "Extension was updated" node tests, test_dropped_connections_dont_spam_stderr RED->GREEN; content.js reload behaviour verified in the harness (message shown, polling stops); suite 115 py + 15 node green.
Final: minor (deferred): no fetch timeout in background.js (a hung API leaves stale numbers).
Final: minor (deferred): no socket timeout on the API handler (idle connections pin handler threads).
Final: minor (deferred): /api/status scans the coins table (~350 ms at 1M coins).
Final: minor (deferred): box found by id (a page element with the same id breaks it); not in a closed shadow root.
Final: minor (deferred): 503 / API-port-taken also show "Tracker not running".
Final: minor (deferred): narrower than the addendum -- no `started` in /api/status, age shown but not the launch clock time, one grade line instead of per-moment.
Final: minor (deferred): test gaps -- STOP stops the API (verified by hand), held write txn vs reads (verified by hand), run_all doesn't say "skipped" without node.
Final: minor (deferred): MINT_RE.match -> fullmatch (done in passing), revive watches ApiThread not serve_forever, refresh while document.hidden.
