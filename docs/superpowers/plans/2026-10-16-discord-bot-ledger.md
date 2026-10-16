# SDD ledger — plan: docs/superpowers/plans/2026-10-16-discord-bot.md

Executor: inline, worktree .worktrees/discord-bot, branch discord-bot (from master 8e04e45). Owner approved "Yes, build it" (16 Oct). Spec read: docs/superpowers/specs/2026-10-16-discord-bot-design.md.
Pre-flight: T1 running_post(coin) consumes the /api/running item shape (mint, symbol, name, age_min, mc, change_h1, change_m5, vol_h1, graduated) -- checked live 16 Oct: consistent.
Pre-flight: T1 texts.scan_reply -> T3 scan_info -- consistent (embed dict).
Pre-flight: T1 find_addresses / looks_like_coin -> T3 is_known_coin, T4 decide -- consistent.
Pre-flight: T2 RunningQueue + State -> T5 Runner.tick -- consistent.
Pre-flight: T3 TrackerClient / DexClient / TtlCache / PerKeyLimit / scan_info -> T4 decide (scan, known, user_limit) and T5 Runner -- consistent.
Pre-flight: T4 decide actions ("reply", "note", "delete", "notice") -> T5 app executes them -- consistent.
Task 1: complete (commits 8e04e45..782feab, tests: python tests/run_all.py → ALL PASSED)
Task 1: Ruling: texts also exposes money / pct / age helpers and scan_reply takes an optional now (for the age); added test_scan_reply_content (checks no 'runner' outcome text) — needed to test the plan's number formats — cost if wrong: none.
Task 2: Ruling: RunningQueue starts its 2-minute spacing from the last post stored in State (State.last_posted) so a restart right after a post can't post again at once; next_due returns the head without removing it (accepted removes, rejected keeps it at the front) — cost if wrong: none.
Task 2: complete (commits 782feab..386eaeb, tests: python tests/run_all.py → ALL PASSED)
Task 3: Ruling: DexClient.lookup(mint) -> (pair, status) added beside the plan's token(mint) -> pair, because scan_info must tell "busy" (no budget / 429 / error) from "not found"; token() = lookup()[0] keeps the plan's interface; DexClient also takes clock= for tests — cost if wrong: none.
Task 3: Ruling: the "Not a coin I can find" note is shown only when the tracker ANSWERED "not known" and DexScreener answered "no pair"; with the tracker offline or the price budget spent, the reply shows those notes instead (we can't be sure it's not a coin) — cost if wrong: a few unknown addresses get "offline/busy" notes rather than "not found".
Task 3: Ruling: test_dex_budget_never_waits checks the call after the 429 block at +67 s, not +61 s — at 10/min the bucket needs 6 s after the block to refill one call — cost if wrong: none.
Task 3: complete (commits 386eaeb..ec12827, tests: python tests/run_all.py → ALL PASSED)
Task 4: complete (commits ec12827..94ad149, tests: python tests/run_all.py → ALL PASSED)
Task 5: Ruling: the testable core (Runner) lives in discord_bot/core.py, not app.py, so its tests don't need a Discord connection; app.py is only the discord.py layer (to_embed / to_msg / Bot) — cost if wrong: none.
Task 5: Ruling: Runner.tick returns ("post", channel, embed, mint) -- the mint is needed to mark the post accepted / rejected — cost if wrong: none.
Task 5: Ruling: test mode uses TWO private channels: test_channel (posts + scans) and test_guard_channel (the CA guard acts only there), so the dry run never removes a message in a real channel — cost if wrong: one extra private channel for the owner to make.
Task 5: Ruling: channels are configured by NAME (and the server by name or id, optional while the bot is in one server) instead of ids -- the owner is new to coding and ids need Discord's developer mode — cost if wrong: renaming a channel needs the config updated too.
Task 5: Ruling: the bot checks for the STOP file every 5 s (stop_discord.ps1 waits 30 s before forcing), and start_discord.ps1 runs --check first and refuses to start with [todo] lines — cost if wrong: none.
Task 5: complete (commits 94ad149..d800b97, tests: python tests/run_all.py → ALL PASSED)
Task 6: waits for the owner's Discord setup (README); not started -- the bot token is the owner's to create and paste.
Final review: fresh reviewer (opus) on 8e04e45..d800b97 -> "With fixes": Critical C1 State used from a worker thread (Running-now never posts); Important I2 second on_ready = second loop + repeated pins, I3 network errors kill the loop / handler errors silent, I4 pin needs Pin Messages + failed pin re-posts notes, I5 edits of uncached messages unchecked, I6 channel names unchecked (guard deletes inside a differently-named coin-scan), I7 other servers served, I8 Running-now posts with stale numbers, I9 hostile coin names in titles; 14 minors.
Final: Ruling: re-graded to Important (user-visible): removal log lacks the address (spec §7); notice sent although delete failed; rate-limit note repeated per message (spec "one polite note"); start-up errors as tracebacks (spec "plain message") + pid left behind + token BOM; scan lacks "graduated ... and when" / "how busy" (spec §6); the CA not copyable on phones (spec "copyable text") — cost if wrong: a slightly bigger fix pass.
Final: Ruling: I8 + the declined "tracker list is often stale" item — the bot re-checks each coin's live numbers with its OWN DexScreener budget right before posting (and re-applies the +20% / $10K / $2K rule); a coin that no longer qualifies is dropped, a busy budget waits for the next round; the tracker's list (even if stale) is only the candidate list — cost if wrong: up to 1 DexScreener call per post (<= 1 per 2 min).
Final: Ruling: declined item "the bot's 60 s poll draws on the tracker's DexScreener budget" — kept: the tracker's RunningCache only takes SPARE tokens (try_take, never waits) and caches 60 s — cost if wrong: <= 2 spare calls/min of the tracker's budget.
Final: Ruling: declined items kept as the spec has them: names-vs-ids choice (its consequence I6 is fixed by resolving names to ids at start), DexScreener burst 2, missed glued / zero-width / attachment CAs, vanity "pump" wallets, test-mode posts stored in state.db, cut signatures at 4,000 chars, stdout encoding, premium automation / VPS / callouts out of scope — cost if wrong: as the reviewer described (all small).
Final: minor (deferred): degraded scan answers (tracker offline / busy) are cached 60 s like good ones
Final: minor (deferred): Rules.bot_channels unused; premium_role required but not checked
Final: minor (deferred): PIN_PREMIUM says "~23 Oct" (spec-supplied text; goes out of date)
Final: minor (deferred): --check says "tracker API answering" even when the list is stale or empty
Final: minor (deferred): forwarded messages (message_snapshots) carry CAs past the guard
Final: fixed C1 State from a worker thread — test_tick_from_worker_thread RED→GREEN, suite ALL PASSED
Final: fixed I2 second on_ready (second loop, repeated pins) — test_ready_twice_one_loop_one_pin RED→GREEN, suite ALL PASSED
Final: fixed I3 network/round errors kill the loop, silent errors — test_round_survives_errors RED→GREEN (it also found that str() of some aiohttp errors raises: safe_str), suite ALL PASSED
Final: fixed I4 failed pin re-posts notes + Pin Messages missing from README — test_failed_pin_deletes_note RED→GREEN, README updated, suite ALL PASSED
Final: fixed I5 edits of uncached messages — test_uncached_edit_is_guarded RED→GREEN, suite ALL PASSED
Final: fixed I6 channel names unchecked — test_unresolved_coin_scan_turns_guard_off + test_renamed_scan_channel_still_works RED→GREEN, suite ALL PASSED
Final: fixed I7 other servers — test_other_server_ignored RED→GREEN (+ README: Public Bot off), suite ALL PASSED
Final: fixed I8 stale Running-now numbers — test_post_uses_fresh_numbers RED→GREEN, suite ALL PASSED
Final: fixed I9 hostile coin names — test_hostile_names_cleaned RED→GREEN, suite ALL PASSED
Final: fixed (re-graded) removal log + no notice on failed delete — test_delete_failure_no_notice_and_log_has_address RED→GREEN, suite ALL PASSED
Final: fixed (re-graded) one rate-limit note per minute — test_scan_note_once_per_window RED→GREEN, suite ALL PASSED
Final: fixed (re-graded) plain start-up errors, pid not left, token BOM — test_start_errors_plain + test_token_with_bom RED→GREEN, suite ALL PASSED
Final: fixed (re-graded) scan graduation time + activity — test_scan_shows_graduation_and_activity RED→GREEN, suite ALL PASSED
Final: fixed (re-graded) CA copyable on phones — test_ca_in_message_content RED→GREEN, suite ALL PASSED
Final: Ruling: test fixtures updated for the new behaviour, not weakened: make_runner / runner() now call configure() with channel ids (as on_ready does) and FakeDex returns live numbers for the pre-post re-check; the hostile-name test allows the "($SYM)" parentheses our own title format adds — cost if wrong: none.
