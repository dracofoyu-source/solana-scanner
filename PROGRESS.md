# Solana runner scanner — progress (resume from here)

## >>> RESUME HERE <<<  (updated 3 Nov 2026 10:40 EST: pump.fun blocks the server; back-off live; earlier notes below)
**3 Nov 2026: pump.fun's Cloudflare challenges the SERVER's IP since 2 Nov 15:55 UTC** (403 `cf-mitigated: challenge` on
candles + trades; the same request from a home IP gets 200). Details: `../research/tracker-403-2026-11-02.md`. Owner (question
box): "Back off + check another source" -> **7abb537 LIVE 3 Nov 10:26 EST** (tracker + Discord restarted): a challenge counts
as a passing failure (status 0), so grades keep their 168 h retry; after 5 challenges in a row a lane pauses, 1 test call an
hour, auto-resume on a real answer; Discord bundles answer "unavailable" -> post at once with "couldn't check". Both lanes
paused 10:27. GeckoTerminal checked (works, ~200k calls/month); owner: no paid source for now. **7 Nov: check whether
pump.fun answers again; if not, ask the owner before 8 Nov 14:00 UTC** (the first blocked coins hit 168 h). No routing
around the block (other IPs / home / challenge-solvers).

**30 Oct 08:25 EDT: SWITCHED TO pump.fun's WEBSITE API -- LIVE (master 2f1c187), trade downloads + practice picks back; fill-in RUNNING** (owner OK'd both restarts via AskUserQuestion: "Restart now (Recommended)" for tracker + Discord at 07:28, "Restart tracker now (Recommended)" at 08:04).
- Live re-grade check (246 coins launched 20-26 Oct, old saved grades vs the new candles, branch code): 1,358/1,386 moments same label. Of the 28 differences 26 are RULE TIMING, not data: 18 coins graded 20-21 Oct, before the odd-curve rule (3da0803, 22 Oct 22:09), now come out graded=3 (old candles give the same odd=True), and 15 old graded=2 now complete+odd (=3); 2 dust coins (<0.01x launch) have different peaks but are odd either way. Normal coins (184, graded 1 both): 2/1,104 moments flip, both at the 10x line (9.89->10.04, 10.09->9.96). Entry within 1%: 85%, within 5%: 97%, symmetric (median 1.0). Results: scratchpad regrade_result.json (session 853d40d1).
- 07:28 deploy 06de202 (tracker + Discord). Found: trades starved (1 trade job done in 10 min). Measured: pump.fun's CANDLES share a small per-IP budget (7 fast calls -> 429 retry-after 4 while x-ratelimit-remaining said 599; sustained ~6-15 OK/min, varies with their load) but the TRADE LIST does not (30 back-to-back calls, all 200; 0 429s since). One bucket + one worker let ~1,900 outage grades (5-8 candle calls each) block the live trade downloads.
- Fix db308d1 + 2f1c187 (branch pump-lanes, ff-merged): Http.lane() = "<host>/<first path part>" bucket + stats; trades lane 60/min burst 2 (PUMP_TRADES_PER_MIN); candles keep PUMP_PER_MIN 20 (unchanged: live_context's TEN_FALLBACK_S reads it -> live fingerprint untouched); trade jobs in their own JobQueue + Worker "pump-trades" with own Http; status line pump= (sum) + pump_lanes= + trade_queue=. Review workflow wf_82b92651-517 (3 lenses + verify): 1 confirmed low (status_line looped over live dicts) -> fixed 2f1c187. Full suite 51 files pass.
- 08:04 tracker-only restart. First 10 min: trades lane 33 calls 0 x 429, trade_queue=0, practice picks back (P10); candles 105 calls 49 x 429 -> grades ~3/min; grade backlog ~2,020 (est. 10+ h, longer after rearm).
- Fill-in (tools/backfill.py trades --until 1793355998 = coins launched before 30 Oct 06:26 EDT): first run 78 coins / 64,027 trades at 40/min, stopped cleanly (BACKFILL_STOP), restarted 08:21 at --per-min 100: 1,865 left (~4 h). Log data/v1/backfill_log.jsonl, data/v1/backfill_run.out. Discord bot unchanged since 07:28 (its files on disk are 2f1c187, backward compatible).
- NEXT: (1) when the fill-in ends: `tools/backfill.py rearm --until 1793355998` dry run then --apply (outage grade retry windows expire from 30 Oct 09:39 EDT); (2) the ~1 h of coins launched 30 Oct 06:26-08:04 EDT whose 10-min download was dropped while trades were starved: a second fill-in pass with --until 1793361836 AFTER 09:05 EDT -- first check reasons() skips coins whose live 60-min grab exists (a live first grab at 60 already covers from launch); (3) re-schedule the 2nd clean lab test only after the grade backlog clears (est. 31 Oct-1 Nov) -> ask the owner; Windows task "Candle lab test (Fri 30 Oct)" + Claude task solana-lab-ready-check stay DISABLED; (4) optional: lower PUMP_PER_MIN to ~10 if candle 429s stay ~50% (same throughput, politer) -- needs a restart = owner OK.
**29 Oct ~19:40 EDT: SWITCH BUILT ON BRANCH pumpfun-v3 (1d9d455 + 471074c), NOT DEPLOYED -- review found 2 blockers to fix first** (usage limit hit mid-review). Branch: tracker/config.py, trades.py, grader.py, http.py, main.py, discord_bot/bundles.py, tools/backfill.py + tests (full suite 50 files pass + test_backfill 6). Lab fingerprints unchanged (88b9e838 / 6a863d21 / live 4f6c3371). Fri 30 Oct lab test + report task stay PAUSED. Review + validation workflow result: C:\Users\sai\.claude\projects\C--Users-sai-Claude-Workspace\853d40d1-b5f4-4d43-939b-d042ec5ffe23\subagents\workflows\wf_a138414b-3c5\journal.jsonl (read ALL confirmed findings there; output truncated in chat). **Fix before deploying:** (1) trades.parse_trade: PumpSwap trades of some pools come with priceQuote = null (CRNoMoJk..., HQanwijp..., Ektw1K6u..., Raydium-launched coins) -> float(None) fails the whole page -> grab dropped; old code saved price 0.0 -> use `float(t["priceQuote"]) if t.get("priceQuote") is not None else 0.0` (+ test; backfill uses the same parser). (2) trader.address is sometimes a relayer for many users: 61uUYv7j...'s 138 tiny PumpSwap buys all show 6aoydRbsFroMCwT5j9DWUJpeApcUGv95nLU2AXFGryo2 where the old list had 97 different wallets (distinct wallets 261 -> 167); also 1:1 renames (HWGoJ1Ha -> HuTshmtw, Fg9U5Ckj -> Fee1LFgC on 6i9uhjYL). Plan: survey all 26-27 Oct saved grabs vs v3, map many-to-one signers to per-trade ids (addr:txId) and per-coin ones to addr:mint (config PUMP_PER_COIN_WALLETS has HTVZVEQM...), then recheck n_buyers/top shares/bot_trade_share. Reviewer data on the server: ~/tmp/review-v3-data (raw v3 pages, 19 coins). (3) The live re-grade check (~250 coins) did NOT run (agent hit an API error): run it before deploying. Deadline notes: outage coins' grade5m give up from 30 Oct 13:39 UTC (then use `tools/backfill.py rearm`); 1m history verified ~10 days back (fill in within the week). Deploy = merge pumpfun-v3 into master, `bash candle-server/deploy_code.sh solana-scanner candle-tracker candle-discord` (ASK THE OWNER before the restart), then on the server `tools/backfill.py trades --until <deploy ts>` (dry run, then --apply), then `rearm`, then re-point the Friday lab test (Windows task "Candle lab test (Fri 30 Oct)" disabled + Claude task solana-lab-ready-check disabled).
**29 Oct ~17:45 EDT: pump.fun SWITCHED OFF swap-api v2 (410 "deprecated") on 28 Oct 03:06 EDT -> the tracker has had NO trade downloads and NO grades since; owner chose to move to pump.fun's website API (frontend-api-v3), IN PROGRESS** (owner: "i hit my limit can you keep going" -> AskUserQuestion "pump.fun's new address (Recommended)"). Seen from tracker.out: s410 from 28 Oct 03:06, trades done stuck at 5,881 since 28 Oct ~12:00, grade5m "done" racing (each fails), practice 0 picks, feed gap ~4 h. Failed coins stay graded=0 (left out, NOT mislabelled). Laptop was off 27 Oct ~18:00 -> 29 Oct 16:36 (no 28 Oct retrain; P8-20261027 current). **Research** (6-agent workflow, live from the server, read-only): research/pumpfun-410/REPORT.md + sources.json. Winner: `frontend-api-v3.pump.fun/candles/solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp/{mint}?res=1m|5m&count<=300&measure=price_native[&to=ms]` + `/trades/solana:.../{mint}?limit<=100&after=0-0-0-0` (oldest first, cursor): free, no key, no challenge from the server, x-ratelimit-limit 600/60 s; 5,530/5,530 saved 27 Oct trades identical; tracker grade() on new candles = same runner label 42/42; 1m history complete 10 days back -> backfill possible (do it within the week). Backups found: Jupiter datapi v2/charts (78/78 labels, keyless, unofficial), PumpApi free firehose + hourly archive, GeckoTerminal (candles only, ~5 calls/min real), Helius (~7.6M credits/mo = paid + needs a PumpSwap decoder). **Fri 30 Oct lab test PAUSED** (Windows task disabled + Claude task solana-lab-ready-check disabled): it can't be clean until 27-29 Oct are filled in. Also today: GitHub backup of solana-scanner was blocked since 26 Oct (2 tx-signature false alarms in research/data_sources/... -> allow.txt; plus a live-log race fixed in github-backup/sync.py) -> pushed again 17:20. Laptop disk 9.3 GB free (Claude app VM ~15 GB, owner's Codex videos ~7 GB).
**24 Oct 18:31 EDT: CLEAN LAB TEST RAN: 0 of 135 tries passed -> no alerts; the SECOND clean test is Fri 30 Oct 6 AM (Windows task)** (owner, after my correction that the data was already clean today -- the 15:46 dry run said clean YES, 7.87 days, 7-day minimum kept -- AskUserQuestion: "Now + Fri 30 Oct (Recommended)"). Freeze **20261024-183054-c441** (dataset_all_2026-10-24_1820: 162,330 usable coins over 7.98 days; learn 15 Oct 15:50 - 20 Oct 10:44 EDT, check A -> 22 Oct 01:02, check B -> 23 Oct 15:20; learn + check took ~1 min on the server, the copy + build ~10 min). Same failure as 19 Oct: hit rates beat the base (often 5-25x) but EVERY try loses on the $50 paper test. Nearest misses: H4a@T5/1% (A 102 alerts, 5 winning coins, 4.9%, -$1,898; B 57, 3, 5.3%, -$789), H3@T10/5% (A 426/7/1.5% -$8,316; B 267/4/1.5% -$4,954), H13gb@T10/5% (A 476/11/2.0% -$10,879; B 251/7/2.7% -$3,569). From H4a's numbers: with runners sold at 10x (~+$450 each), the losers lost ~86% of their $50 on average, so break-even needs roughly a 9% hit rate. Reports research/lab-run-2026-10-24-report.md + -learn.md; log data/lab_test_2026-10-24.log. Live ideas unchanged (none). **Fri 30 Oct**: Windows task "Candle lab test (Fri 30 Oct)" (the Tue 27 Oct task was removed) -> tools/lab_test.ps1; earliest clean snapshot ~Fri 30 Oct 02:00 (its learn must END after this check B end, 23 Oct 15:20; data lag 27 h), so at 06:00 checks ~23 Oct 17:45 -> 29 Oct 03:00 (~2.7 days each). Claude task solana-lab-ready-check -> Fri 30 Oct 08:15 ("Solana lab test report (Fri 8:15 AM)"). Correction on record: my first question wrongly said a test today would lift the 7-day rule and "use up" the days (the lab learns on all days; only the check days must be new).
**24 Oct ~15:30 EDT (SUPERSEDED ~18:20 by the line above): CLEAN LAB TEST RE-SCHEDULED -> Tue 27 Oct 6 AM, started by a WINDOWS task** (owner asked "progress so far?"; AskUserQuestion -> "Tue 27 Oct 6 AM (Recommended)"; passing tries go live on the tracker only, pre-approved, never Discord). The Thu 22 Oct 06:00 Claude task failed at once ("You've hit your weekly limit"), so no clean test has run since 19 Oct. Now: Windows task **"Candle lab test (Tue 27 Oct)"** (one-time 2026-10-27 06:00, StartWhenAvailable, WakeToRun, battery OK, 8 h limit, conhost --headless) runs **tools/lab_test.ps1** -Note "owner 24 Oct: 'Tue 27 Oct 6 AM (Recommended)'; re-run of the missed Thu 22 Oct test; passing tries go live on the tracker only (scheduled run 27 Oct)" -> `server_lab.py --log data/lab_test_<date>.log test-run --go`; Claude task **solana-lab-ready-check** re-pointed to Tue 27 Oct 08:15 ("Solana lab test report"): reads the log, waits / `--resume`s if needed, reports, commits notes. **bb95d33**: lab_test.ps1 + practice-train refuses (exit 2, nothing done) while a serverlab-* unit runs (19 Oct learn/check took ~20 s each; copy + build ~15 min, so the 7:30 retrain normally doesn't overlap). test_server_lab 30/30. Why Tuesday: the lab learns on everything from 15 Oct, but checks A/B must be days no freeze has checked (clean_guard: learn END after the 19 Oct check B end); more days = bigger check periods (~2 days each vs ~1.5 now). **Practice**: today's 07:30 retrain was cut off (laptop powered off 07:37 by SYSTEM, back 08:08; task result 0x40010004); re-run by hand 14:59 -> **P5-20261024 current** (10,636 counted coins 15 Oct 15:50 - 23 Oct 02:24, 101 runners). Scoreboard (API): P1 66 graded 2 runners -$1,139.70; P2 141 graded 4 runners -$2,223.80; P3 44 graded 0 -$779.46 -> 251 picks, 6 runners (2.4% vs base ~0.35%, ~7x) but -$4,143 on the $50 test (same story as the 19 Oct lab run). P4 116 picks since 23 Oct 15:38, first grades ~17:00 24 Oct. **pump.fun block (fixed by eaa2c33, tracker restarted 23 Oct 15:28)**: no practice picks 22 Oct 15:31 -> 23 Oct 15:38; trade downloads: 0 done 23 Oct 06-12h, ~1,080 dropped 23 Oct 00-15h (lab weight 0); grade1m failed ~1,230 (22 Oct 12h -> 23 Oct 06h; coarse 5-min grades), grade5m 0 done 22 Oct 18h -> 23 Oct 12h then caught up (1,802 done 23 Oct 12-18h). Not recorded in the gaps table (no pumpfun reason). Laptop disk now 32 GB free.
**23 Oct 07:29 EDT: DISCORD -- MC CHANGE ON THE POST (no reply spam) + CA BOX BACK, LIVE** (owner: "instead of it spamming and showing down 50% make it show the mc change beside the original post" + "add the old click to copy CA for pc users. but also keep the hold to copy ca for mobile users"; owner chose "Yes, restart now"). Master f8a1fc9 (branch discord-mc-edit, tests first, full suite ALL PASSED): no tracking replies any more; the post's first line becomes "MC $33.0K → $16.5K (-50%, best 2.4x) · Liq .. · Age .." (app.edit_post swaps only the MC part), edited when the MC moved 10% since last shown (tracking.SHOW_MOVE), at 2x/3x/5x/10x/-50% (still recorded in `hit` for /stats) and at 24 h; max 20 edits a round (core.EDITS_PER_ROUND); state.db tracked got column `shown` (added on open). Short card has the "Contract address" code box again; bare address text above it stays. **Shipped by hand** (deploy_code.sh would also send 3da0803's grader, not on the server): server bot files checked = master first; backup ~/candle/backups/discord-before-mc-edit-20261023 (files.tar + state.db); 11 files copied via git archive; 103 discord tests pass on the server; ONLY candle-discord restarted 07:29:21 (up 07:29:29); 3 min later 40/183 followed posts edited, 0 problems. DEPLOYED_COMMIT unchanged. Restore point: restore-points/2026-10-23-discord-mc-edit (+ the server backup). Old reply messages already sent stay.
**23 Oct: callout PREDICTIONS (Part 1) moved to its own session** (local_217c049d; branch callout-predict; plan docs/superpowers/plans/2026-10-22-callout-predict-and-buy-PLAN.md there). Owner: pass bar = 2x gate, Part 2 paper even if it fails, OK to record numbers at post (later restart). Thu 22 Oct 6 AM lab test NEVER RAN (weekly usage limit at 06:00).
**22 Oct 18:12 EDT: MISS CHECK DECIDED: stay on the FREE Helius plan, credit saver on, cap 700k** (owner, AskUserQuestion: "Stay free, raise limit" + "Yes, skip it"; the parent session's own box got the same answer, "Stay free, cheaper"). **Report 22 Oct 17:50** (launch days 17-21 Oct): 119,915 never-graded coins, 7,249 in the 6% sample, 7,245 checked (4,218 graded, 2,742 no trades, 283 other currency, 2 not pump.fun, 0 too busy, 0 failed); the tracker's own runners those days 276. The 1 flagged runner (CGG4zV.. "LOVE", 18 Oct, 13.2x at minute 60) is FAKE per the parent session's 4-agent check ($0.55 dust coin; the "10x" = one 0.018 SOL bot round-trip of ~2 s that crossed a minute boundary, so it passed "held on 2 candles") -> **0 real missed runners**, 95% bound ~10 a day (<= ~16% of all runners). **pump.fun weekly audit** (22 Oct 08:26, 200 coins, low priority): 124 graded so far, 0 runners, agrees with Helius on all 13 shared coins; same launch days (19-21 Oct) the tracker's graded candidates had 165 runners / 5,903 = 2.80%. **Credits** (misscheck.db): 179,100 over 7,245 checks = 24.7/coin (median 20, p90 30, max 480); 7,158 coins took 2 pages; short_then_more 0 of 7,243, and EVERY coin's last page came after a short one -> the stop saves 10/coin (~14.7/coin). Month so far 184,840 (pace ~36k/day: the old 300k cap would have hit ~25-26 Oct); now ~1,450 coins/day x ~15 = ~21k/day = ~650k/month. Not chosen: Developer $49 (every coin ~17.8M/mo, ~10.6M with the stop, vs its 10M; ~85% sample would fit). **Commits** 90f2422 (the parent session's `git add` committed this session's config edit under its message) + 6351d7c (comment fix: while the stop is on a later page can't be seen; set it False for a while to re-check). Only tracker/config.py: MISS_CREDIT_BUDGET 300_000 -> 700_000, MISS_STOP_ON_SHORT_PAGE False -> True, MISS_SHARE 0.06 unchanged; misscheck tests 20/20 (laptop + server). **Shipped by hand**: server config.py checked = 8d3dbd0 first (backup ~/analysis/before-6351d7c/config.py), HEAD's copied (sha256 81ec3cfd..), ONLY candle-misscheck restarted 18:12:48 (first coin after: 1 page, 10 credits); tracker NOT restarted (it doesn't read MISS_*); DEPLOYED_COMMIT unchanged; another chat's uncommitted extension/ edits untouched. Free plan: miss check 700k + tradefeed test 800k > 1M, so still never both in one month. Follow-up already started by the parent: count how many of the tracker's OWN runners are fake dust/boundary spikes (before Sat's lab test).
**21 Oct 07:43 EDT: practice review 2 LIVE + first daily retrain worked** (owner: "Restart now"). Master 6895fe2 (= f7e5635 practice review 2 + the other session's free-fixes 8d3dbd0): server tracker/ was checked file by file (only alerts/api/main/practice/scanner differed), backup ~/candle/backups/tracker-before-practice-review2-20261021-0742, the 5 files copied, clue 88b9e838.. + rules 6a863d21.. unchanged, tracker restarted 07:42:57 (API up after ~65 s), live on, err empty. Tests: 43 files on the laptop + grader/alert_grader/trades/practice/main on the server in a temp copy of HEAD (the laptop runs failed only because its disk had < MIN_FREE_GB 5 free). **Daily task 07:30 made P2-20261021** (installed ~07:41, current, running=True); P1 made 60 practice picks overnight (graded 24 h after each pick). **WARNING: the laptop's C: drive is nearly full (~1.8 GB free of 239 GB; Candle is ~15 GB of it)** -- the daily retrain and the Thursday test each need a few GB free on the laptop; the laptop test suite needs >= 5 GB. **08:00: owner "Clean up as much space as possible" -> 11.7 GB free** (removed: 5 idle Claude sessions' temp folders, this session's scratch data copies, Temp\candle-push = the 19 Oct move upload, Temp items > 2 days old, npm/pip/Go caches; owner's own files untouched).
**20 Oct 22:07 EDT: 3 FREE TRACKER FIXES LIVE (owner asked "speed it up ... buy helius?" -> research: Helius speeds up nothing the tracker does; owner chose "Build and switch on now" + "Keep 'prove on free'" for the miss check).** Master 65df83b + 8d3dbd0 (= 5dc7e6b + 40a12f2 on 33eb57b). (1) The 10-minute trade download decides on the coin's 10-minute snapshot (new coin columns m5_at10 / peak_at10, set by snapshots.apply_snapshot at age 10; graduation counts only by the job's due time). Why: late jobs read the 15-minute snapshot -- in 43 h 65 of 1,988 coins busy at 10 min were skipped (lab weight 0) + 22 dropped. (2) Trade checkpoints needing no download are settled (3) when scheduled (trades.decided_now; a 10-min job without its 10-min snapshot is still queued) -> 'dropped' now counts only real downloads (was 593 on 20 Oct, ~98% quiet coins). (3) First grab may take TRADE_MAX_PAGES_FIRST = 80 pages (60-min top-up keeps 40): ~43 busiest coins/day (~4.5% of runners) used to stop short of launch. Review (3 lenses + skeptics): 100 pages would land >= T10+337 s, past scanner.LIVE_MAX_LATE_S[10] = 300 s -> capped at 80 (lands ~T10+277 s when on time); test pins it. Lab clue code + CLUE_CONSTANTS untouched (24 Oct run mixes old/new collection days -- owner accepted). Full suite ALL PASSED. **Shipped by hand** (practice review 2 f7e5635 is merged but NOT on the server): 10 files from 40a12f2 (= server's 33eb57b + the fixes) copied after checking server copies = 33eb57b; old copies in ~/analysis/before-8d3dbd0; DEPLOYED_COMMIT not changed (still e420efb). Tracker restarted 22:07:38, live + practice on, api back 22:08:42 (port was held ~60 s), columns filling, 99 quiet checkpoints settled in the first 2 min. Next deploy of master (deploy_code.sh) carries both review 2 and these fixes. Not done (owner didn't ask): pump.fun clock-minute limiter; live 10-min rows of grabs that run long still go 'late' (no idea live).
**20 Oct ~22:06 EDT: PRACTICE PREDICTIONS LIVE + LAB TOOL + THURSDAY TEST SCHEDULED** (owner: "is there a way to start today? ... people waiting" -> "Thursday 6 AM, clean"; "work on a prediction bot now with the available data ... keeps improving" -> "Yes, build it" + "My laptop"). **Practice** = learning only: never a buy signal, never real alerts, never to Discord customers. tracker/practice.py loads data/lab/practice/current.json -> <vid>/manifest.json + models (refuses other library versions / broken files; re-reads every 5 min); scanner scores practice tries after the real ones, picks -> data/v1/practice.db (graded like alerts; daily cap 500/try); GET /api/practice (current, versions, picks, by_version, scorecard; review 2 adds running/why_off); status line `practice <vid>: N picks today` / `practice off: <reason>`. Merged eaf2d08 (544a47a + c6ff156; full suite ALL PASSED), **server got tracker/practice.py, scanner.py, api.py, main.py, scorecard.py by hand 21:44** (server copies = e420efb checked first; old copies ~/candle/backups/tracker-before-practice-20261020-2144; clue 88b9e838.. + rules 6a863d21.. unchanged), **tracker restarted 21:45 (owner-approved, ~60 s until the API answered), err empty**. **Review 2 (000ebf2, merged f7e5635) is NOT on the server yet** (landed after the deploy: refused version shown as running=false, only the lab's own ideas, cap survives restarts -- all low; needs one more tracker restart, ask the owner; then copy tracker/practice.py, scanner.py, api.py, alerts.py (server copies = eaf2d08) and main.py = free-fixes' main.py (branch free-fixes 8d3dbd0 is built on f7e5635: ANOTHER SESSION shipped its 6 tracker files by hand 22:06 with review 2's main.py lines taken out, and restarted the tracker 22:07 -- practice still live after it)). **Lab tool** tools/server_lab.py (f010032 + review fixes bfed9f1, merged 33eb57b, 29 tests): check-code / test-run [--go] [--note] [--resume FREEZE] (clean guard: learn must start after the last freeze's check B) / practice-train [--go] (NOTE: even without --go it copies + builds + trains on the laptop, ~7 min) / clean-up [--work]. **P1-20261020 installed 22:06** (5,827 coins busy at 10 min, 15 Oct 15:50 - 19 Oct 18:56, 63 runners; tries H13gb@T10/1% thr 0.0193 + H13lr@T10/1% thr 0.053; in-sample numbers only); tracker log "practice: live -- version P1-20261020: 2 practice tries running"; Radar tab practice box (bot edcceaa, deployed with deploy_code.sh, dashboard restarted) shows it. **Daily retrain**: Windows task "Candle practice retrain" 7:30 AM (StartWhenAvailable; tools/practice_daily.ps1 -> clean-up + practice-train --go; log data/practice_daily.log). **Thursday**: scheduled Claude task solana-lab-ready-check (title "Solana lab test (Thu 6 AM)") fires Thu 22 Oct 06:00 EDT: check-code, then `test-run --go` (owner pre-approved: passing tries go live on the tracker), report + notes. The Saturday check is replaced by it.
**20 Oct 15:43 EDT: HELIUS MISS CHECK LIVE on the FREE plan (owner, AskUserQuestion: "Buy Helius for this" -> "Prove it on free first" + "Yes, once it passes tests").** Question: how many real 10x runners does the candidate rule never look at? **Why the pump.fun weekly audit can't tell** (200 coins, first Thu 22 Oct 08:26; unchanged, still runs as a cross-check): 17-19 Oct = ~24,600 never-graded coins/day vs ~54 caught runner coins/day (~2,000 candidates/day); 0 runners in 200 only says "< ~520 missed a day (91%)"; and its 5-min-only grade recognises just 71% of known runners (196/277; moment 2: 151/221). pump.fun budget: avg 14.0 of 20 calls/min (saturated 9 AM-7 PM EDT, queues to ~1,000), so a free pump.fun audit could do ~1,500/day (< 16% missed after 1 week if none found). Owner asked about Helius instead. **Helius facts (docs 20 Oct):** getTransactionsForAddress = 10 credits per 100 returned txs (10 minimum, failed answers free), filters status/blockTime, asc; needs maxSupportedTransactionVersion 1 (0 is refused). Pricing page says "archival calls are 10 credits", credits doc says getTransaction/getSignaturesForAddress = 1 -- not used, so moot. Free 1M/mo 10 rps; Developer $49 10M/mo 50 rps, extra $5/M. **Probe:** 149/149 trades of a busy coin's first 10 min = pump.fun's list; a 3,922-trade runner got the tracker's exact grade at all 6 moments. **Built** tracker/misscheck.py (aed8451 + 9a0c764, tests first, 20 tests in tests/test_misscheck.py; full suite ALL PASSED): its own process, server unit **candle-misscheck** (enabled, Nice 10, exit 2 = refused on purpose -> no restart; added to candle-server/install_services.sh + README + WATCHDOG.md section 4); reads tracker.db read-only; never-graded coins (is_candidate False, not instant) >= 25.5 h old, from MISS_FROM 17 Oct, hash sample MISS_SHARE 0.06 (~1,500/day), oldest first; all pages; TradeEvents via tradefeed's decoder; candles = 1-min to hour 15 + 5-min after (what a normal grade gets); grader.grade. Statuses: graded / no_trades / not_sol (curve in USDC: TradeEvent has 0 SOL) / graduated (curve completed but no graduation in tracker.db) / not_pump / too_busy (> MISS_MAX_PAGES 20) / failed (5 errors). Results + credits in data/v1/misscheck.db (one transaction per coin); runner coins' trades kept (runner_trades). Budget MISS_CREDIT_BUDGET 300,000/month (the free plan's 1M is for everything: never run the tradefeed test, cap 800k, in the same month without lowering one). **Validate** (40 tracker-graded non-migrated coins, 5,740 credits): 221/228 grades the same; 6 = one USDC-curve coin (DywZVK..; fixed: not_sol), 1 borderline (BmBnm9.. m2: tracker 10.01x, Helius 9.94x, same entry). Also: **2 of the 40 had completed their curve with no graduation in tracker.db** (PumpPortal's migrate feed misses some; CYpN5U.., 2PRoYt..) -- a possible miss path, counted as "graduated unseen". **Shipped by hand** (the Discord chat's work is still uncommitted): tracker/config.py, tracker/misscheck.py, tests/test_misscheck.py copied after checking server copies = HEAD (old config in ~/analysis/before-aed8451); DEPLOYED_COMMIT unchanged; tracker NOT restarted (it doesn't use the MISS_* settings). Server tests: misscheck 20, tradefeed 27, grader 24, main 30, live_tries 11 all pass. **First 63 coins: ~26 credits each** (higher than the 12-22 estimate; no_trades 24%, each 20 = 2 calls), 0 errors, 0 missed runners; backlog ~3,900 coins (~2.5 h), then ~1,500/day -> the 300k cap lands ~24-25 Oct. Report (read-only, any time): `ssh ... 'cd ~/candle/solana-scanner && venv python -m tracker.misscheck report'`. **NEXT (~22-23 Oct):** read the report (missed runners per day vs the tracker's own, credits/coin, short_then_more; if 0 -> MISS_STOP_ON_SHORT_PAGE True saves ~10/coin), then ask the owner (AskUserQuestion): upgrade to Developer $49 (autoscaling OFF; owner does it at helius.dev) and every coin (at ~26/coin ~19M credits/mo = over 10M -> ~$95/mo with extra credits; ~16/coin with short-page stop ~12M -> ~$60/mo) or a ~12,000/day sample inside 10M. Then set MISS_SHARE/MISS_CREDIT_BUDGET (config only, restart candle-misscheck only). Follow-ups: price USDC-curve coins (find the quote fields; ~5% of checked so far); decide what to do about missed graduations in the tracker's feed; tradefeed's decoder has the same 0-price blind spot for USDC curves.
**20 Oct 07:16 EDT: RUNNER GRADE FIXED + RE-GRADED + LIVE (owner chose "Held 2 candles", OK'd re-grade + restart, chose "copy only grading files").** A 10x now counts only when HELD: on two candles in a row (the 2nd starts after the 1st ended), a candle's top counted at most 3x its own open/close; peak = best price held on 2 candles; p24 at most that peak. Coins whose 5-min and 1-min pump.fun price lists disagree > 2x for the same minutes (69) -> graded=2 "history incomplete" (grader + alert grader). Commit efc20c8 (tests first; full suite ALL PASSED). Why: a third of minute-5 "runners" (~half at minute 60) were one dust candle 10x-4,000x, mostly at the migration minute; the $50 test sold each at 10x. Re-grade (tools/regrade.py, saved candles only, 0 coins skipped; backup data/v1/backups/tracker-before-regrade-20261020-111623.db; data/v1/regrade_log.jsonl): runners m2 276->197, m5 209->143, m10 167->99, m15 150->86, m30 131->70, m60 132->61; runner coins 376->247. Tracker down 07:15:21-07:16:26, live on (runners 247), err empty. **Shipped by hand** (another chat's Discord work is still uncommitted in the server tree): only tracker/grader.py, alert_grader.py, config.py, tools/regrade.py and 3 test files copied after checking the server copies = old HEAD; old copies in ~/analysis/before-efc20c8; DEPLOYED_COMMIT not changed. Evidence + table: research/runner-labels/README.md. The 19 Oct lab freeze was learned on the OLD labels; the Sat 24 Oct re-run builds a fresh dataset with the new ones. Miss check (grades.audit=1 had 0 rows): not a bug -- the weekly audit's clock started 15 Oct 08:26, so the first 200-coin audit runs Thu 22 Oct ~08:26 EDT (200/week is small: may find 0-2 runners). Server test quirk: /tmp is a 1.9 GB tmpfs < MIN_FREE_GB, so test_grader's audit test and one alert-grader test fail there with the default TMPDIR (old code too); with TMPDIR on the main disk all pass.
**19 Oct ~21:25 EDT: FIRST REAL LAB RUN (owner chose "Now, real test" with ~3 days instead of 7): NOTHING PASSED -> no alerts.** Freeze 20261019-212358-5dd3 on the SERVER (data/lab/, server venv: Python 3.14.4 -- a laptop-made freeze would be refused by the server tracker). The 7-day minimum was lifted for this run only by a runner script (no code change; noted in lab_log.jsonl). Dataset built on the laptop from a server snapshot (the server's 1.4 GB-capped build was OOM-killed; same clue code 88b9e838..), learn/check on the server (capped, low priority; tracker/bot untouched). 57,945 counted coins over 3.1 days; learn 1.86 d (110 runner coins), checkA/B 0.62 d each (39/45). 135 tries: 87 fail, 39 too few alerts, 9 not carried. Main failure: the $50 paper test loses even where hit rate beats base (H12b creator_runners ~7x base; H5). Nearest: H13gb@T10/1% (A 3/42 runners -$329, B 10/55 +$435). Reports: research/lab-run-2026-10-19-report.md (+ -learn.md). A 7-day re-run checks on days this run never saw (its learn period covers tonight's check days) -> clean. Owner to decide at 6:40 AM 20 Oct whether to keep the Sat 24 Oct re-run.
**19 Oct 06:24: smart-money + Telegram recorders LIVE** (owner: "Yes, turn them on"; master 5e8d189 = the tested combination, tracker restarted 06:24): tracker/smartfeed.py (GMGN smartmoney_cards/trades/sol every 15 s -> 'smartbuys'; ~80 trades/min; `quote` = GMGN's raw quote amount, use `usd`), tracker/tgfeed.py (GMGN tg/messages every 60 s -> 'tgcalls'), shared helper tracker/gmgnfeed.py; status `smart={...}` `tg={...}`; gaps reasons smart/tg. Helius test collector merged OFF (c129f8e). Recording only: clues after the 24 Oct test.
**18 Oct: GMGN feeds built on branch gmgn-feeds (recording only; not merged yet):**
tracker/smartfeed.py (smart-money trades every 15 s -> "smartbuys" day files) + tracker/tgfeed.py (Telegram calls
every 60 s -> "tgcalls"). Data notes for the clue work after 24 Oct: smartbuys `quote` is GMGN's raw quote_amount in
a token the answer does not name -- SOL in only ~88-91% of single-leg rows on 18 Oct (a USD stablecoin or other
tokens otherwise; one row: 133,816 for $155) -- so never read it as SOL, even when legs == 1: use `usd` for size. One
swap can be 2-3 rows (`legs`). tgcalls `mcap` is saved as given (unit unknown). A restart re-reads today's whole
smartbuys file (~1.5 s late in the UTC day), plus yesterday's only in the first hour after 00:00 UTC.
**17 Oct 22:39: X feed LIVE (ac2bf06, owner: "integrate X calls into the coin tracker" -> "Yes, build it"):** tracker/xfeed.py records GMGN's public X-tracker feed (tweets naming a Solana coin; no sign-in; browser UA like Candle's holder map) every 15 s into data/v1/xcalls day files: who, followers, tags, tweet time `ts`, `seen` (when the tracker got it -- live clues may only use seen <= T), the coin, reply/quote targets; blind windows -> gaps table (reason xfeed); status line `x={...}`. 1-hour test: ~5 coin tweets/min, ~8 s lag, ~8 brand-new pump.fun coins/hour tweeted at <= 10 min old. Clue code untouched (24 Oct test unaffected). NEXT (after 24 Oct): X clues (accounts/KOLs/max followers that tweeted the coin by T, seen-time based) + idea H14 in the lab, tested on >= 7 days of xcalls (~25 Oct onward) -> early-Nov round.
**17 Oct ~20:50: Helius free account (owner):** key saved by the owner in secrets/helius_key.txt (gitignored); a
getHealth check works. Plan: 2-3 day live-feed test after the 24 Oct lab test, only if a 2/5-min trade idea is close.
**17 Oct 13:02: Running now fix LIVE** (merge dfb8f44 of daeff14, made by a separate session; owner: "Yes, restart now"): the list's on-demand DexScreener calls get their own allowance (config DEX_LIST_PER_MIN 3, burst 2) in the same bucket, so a busy snapshotter can't starve it; status line shows running={ok, failed}. Tracker restarted 13:02 (pid 10500), live on in 25 s; right after the restart the list refreshed every minute (22-27 s old).
**17 Oct ~12:40: extension 0.4.2 (8f3eda9), owner asked "change from pump.fun to terminal and gmgn to fomo":** the
pop-up's coin buttons are Terminal (trade.padre.gg/trade/solana/<mint>) and Fomo (fomo.family/tokens/solana/<mint>),
one place: extension/links.js; a notification click opens Terminal. The page box still shows on pump.fun / GMGN coin
pages -- and since 0.4.3 (9b995b1, owner "yes please") also on Terminal (trade.padre.gg/trade/solana/<mint>) and Fomo
(fomo.family/tokens/solana/<mint>; Fomo shows coin pages only signed in). Owner reloads the unpacked extension once. A separate session (branch running-now-budget) is fixing the
"Running now" budget starvation; it does not merge or restart without the owner.
**17 Oct 06:40: screens review + fixes LIVE; step 10 rehearsal done.** A 4-angle review workflow of the Radar tab +
extension (each finding checked by a skeptic) confirmed 14 small/medium issues; a fix workflow fixed them in 3
worktrees, each independently checked. Tracker master 9112a7d (74746cb /api/status live "ideas" count + a revived
API thread keeps it + honest "1 in N"; 3ae88f6 the alerts list skips the clue rows; extension 0.4.1 301eb76/94518c7:
each alert judged by its OWN idea's status, late/burst notices, no badge-state rollback, plain grade notes) --
tracker restarted 06:39 (pid 4580), live on in 16.5 s, err empty; full suite ALL PASSED (36 + 25 node). Candle
dashboard main e53ab1b (honest pill "Recording · no idea live yet", #radar/#stocks in the address bar, plain words),
dashboard.py restarted 06:38; all 56 bot test files pass. **Owner to-do: Reload Runner Tracker in
chrome://extensions (0.4.1).** Step 10: tools/rehearsal (README) replays made-up DEMO ideas on a copy of real coins
through the real live code, grader and API (16 Oct 00-05 UTC: 47 alerts, all graded from saved prices).
Known, older issue (not from stage 3): "Running now" goes stale while the snapshotter uses the whole DexScreener
budget (15/min; the list's on-demand call never waits, and it needs 2 calls) -- e.g. right after a restart.

(17 Oct 06:05 EDT: stage 3 steps 4-8 LIVE)
**17 Oct: STAGE 3 STEPS 4-8 MERGED + LIVE.** Owner after the 05:00 reboot: "i give you full permission to run whatever
you need to run. you have my OK for the next 6 hours" (05:16-~11:15); after a second power loss (05:56): "do it again
... then keep going with what you were doing". Master 2a257fb (steps 4-6: LiveRunner in the main loop, alert grading
from the real alert time, the honest scorecard, /api/alerts + /api/scorecard + /api/status "live"; fresh review +
fixes 8904f33) and 92cb048 (step 8: extension 0.4.0 -- badge, desktop notification per new alert, Alerts list; the
OWNER must click Reload on Runner Tracker in chrome://extensions once). Tracker restarted 05:58 on it (pid 7340):
"live: on" after 31.5 s rebuild; `live ideas: none -- Nothing has passed the bar yet` (normal until the owner runs
`python -m tracker.live_tries choose --freeze <id>` after the ~23 Oct lab check). Step 7 Radar tab LIVE in the Candle
dashboard (bot repo main 9d88b5a, worktree Downloads\candle-radar). Step 9 wiring: WATCHDOG.md section 3, the hourly
check and the 9 AM report prompts (scorecard line), AFTER-RESTART.md. Discord note: its #premium callouts can read
/api/alerts later (not built). Full suite ALL PASSED (36 files + extension 14+19 node tests).
Scorecard rules (owner-facing): idea = (freeze, try), never mixed; Proven = 200 graded + the bar on all, on the latest
200 AND on the older/newer half; "no price data" alerts count as $50 lost everywhere; luck limit 0.05 / live ideas.
Follow-up (not blocking): a same-days base rate from tracker.db grades (review M3). Next: step 10 rollout check with
synthetic live tries on a test copy (so the owner sees the cards working before real alerts exist).
Bash-tool lesson: heredocs choke on Python triple quotes -- write patch scripts with the Write tool, then run them.

(earlier, 16 Oct 2026 12:10 EDT; stage 3 note 22:40 EDT)
**STAGE 3 (live alerts + Candle "Radar" tab) -- owner said "Yes, build it" 16 Oct; plan
docs/superpowers/plans/2026-10-16-stage3-live-alerts.md.** Owner: free-only data for now (Helius $49/mo later,
research/live-trade-feed.md). **Step 1 MERGED 16 Oct 22:35 (a87fcdf, owner OK, no restart):** `dataset.row_for /
coin_basis / trade_gate` + context feeding `feed_launch / feed_trades / feed_runner / is_runner /
counts_as_graduation` shared by the lab and live; empty "complete" downloads give no trade clues (7 real coins); lab
code fingerprints ignore line endings. Full suite ALL PASSED. Owner then asked "do a restart for step 1" (told: it
activates nothing; chose "Restart anyway"): restarted 22:41 EDT, **pid 2540**, clean (err empty, api 200, ~10 s gap).
**Step 2 MERGED 17 Oct ~00:30 (164a31f, owner OK, no restart):**
`tracker/live_context.py` (LiveContext: `k` creator/name counts, time-filtered, old tokens taken back out; `w`
downloaded trades with bot wallets frozen 30 s after each launch; proven wallets by grade time; rows via row_for at
2/5 min and at 10 min once the download landed or the checkpoint settled; `rebuild(now)` from tracker.db + day files
with `data/v1/live/cache.json`). Real copy, full day, rows every 10 s: 59,360 rows = the full lab, 3 differ (one old
token). Start ~27 s with the cache, +60 MB. Also two lab look-ahead fixes in dataset.py (NO_WALLET_ID creators; trades
dated by the download they first appeared in) and `.gitignore` `/data/` + the Discord safety samples. Tests 29 + 15.
**Step 3 MERGED 17 Oct ~03:25 (854a1af, owner OK, no restart):** `tracker/alerts.py` (AlertBook, data/v1/alerts.db:
one alert per coin per try, the database refuses edits / deletes / a second grade) and `tracker/live_tries.py`
(data/lab/live.json via `python -m tracker.live_tries choose --freeze <id>` -- the OWNER chooses after the lab check;
`status` / `off`; every load re-verifies the freeze against the RUNNING code, library versions and model files and
refuses with a plain reason; trade ideas at 2/5 min "not live" without a trade feed; plain-words reasons). Proof: on
the lab demo, live fires on exactly the rows past_alerts.csv marks; every frozen try = the lab's functions. Also in
lab.py (before the freeze): exact-float dataset reading, config values in the clue fingerprint, library versions.
Status now: "Nothing has passed the bar yet". **Next: step 4 (scanner + wiring into the tracker; needs a tracker
restart with the owner's OK)** -- notes in the stage-3 plan (lateness limit, store hooks, background rebuild,
mark_migrated COALESCE). Never edit features.py / context.py / dataset.py after the ~23 Oct freeze.
**STAGE 1 DONE -- the tracker replaced the spike on 16 Oct 12:01 EDT (owner-approved plan, Task 10).**
- **Running now:** ONLY the tracker. `start_tracker.ps1` / `stop_tracker.ps1`; data + logs in data/v1/; pid in
  data/v1/tracker.pid (pid 23664 since 12:01).
- **The spike recorder is RETIRED.** It was stopped, its files imported (37 coins, 477 migrations, 5,371 snapshots),
  and spike/pause_trades removed. Never restart it.
- **Final check (16 Oct 11:51, 27.4 h side by side):** launches 26,671 vs 26,617 (0.20%, PASS); graduations 917 vs 916
  (0.11%, PASS); 1,994 coins graded; 13.3 pump.fun calls/min.
- **Feed outage 07:45-11:35 EDT:** PumpPortal answered HTTP 502 and BOTH programs missed every launch for ~3.8 h (the
  gap is excluded from the comparison). It reconnected by itself. Expect such gaps; the lab's time split copes.
- **Grader bug fixed in the same restart (owner OK):** pump.fun sends some candles with high/low = null. 51 coins'
  grading had crashed since 15 Oct 19:12. Fix 131fab3 rebuilds high/low from open/close. The 22 coins whose 24 h grade
  had been dropped were re-queued (no deadline, like every grade5m job).
- **Session job:** d2916296 hourly :47 tracker-only health check (the owner chose hourly; it dies with the session and
  lapses after 7 days -- re-create it with the prompt in WATCHDOG.md section 3 / AFTER-RESTART.md).
- Workspace WATCHDOG.md section 3 and AFTER-RESTART.md now have the tracker's lines.

**Stage 1 (data foundation) history:** built, reviewed and merged 15 Oct (6550644 + 538f379). Spec:
docs/superpowers/specs/2026-10-15-solana-runner-tracker-design.md; plan + ledger:
docs/superpowers/plans/2026-10-15-stage1-*.md. Tests: `python tests/run_all.py`.
**Task 10 mid-check (15 Oct 14:43, 6.2 h):** launches 8,254 vs 8,251 (0.04%, PASS), graduations 259 = 259 (PASS),
19.3 pump.fun calls/min, 4 x 429, 2 real errors (PumpPortal blips, auto-reconnected). BUT trade fetches dropped:
2 min 39%, 5 min 89%, 10-60 min 99-100% -> only ~2 min of trades for most busy coins.
**Owner decision (15 Oct ~14:50): option A** -- fetch each busy coin's FULL history once at 10 min (6.2% of coins pass
the 30-trades/5-min gate at 10 min; all 11 overnight runners did; ~7.5 pages each -> ~10-12 calls/min), a 60-min top-up
for coins still trading, and a deterministic 1-in-5 sample of "early fakes" (busy earlier, quiet at 10 min); each fetch
tagged with its reason. Build carefully (worktree, TDD, review), then restart the tracker. Live 2-5 min data for alerts
= the paid shortlist feed later (stage 3).

**Trade fix LIVE since 15 Oct 15:46 EDT (owner: "put the trade fix live"; merge 27e7c7e into master):** trades fetched
once at 10 min (busy >= 30 trades/5 min, organic graduates, 1-in-10 early-fake sample), 60-min top-up only if still
busy; copycat instant coins never trade-fetched; failed grabs retried until their deadline. Restart retired 12,930
old-schedule checkpoints (state 5) and requeued 7,308. Replay estimate ~19.7 pump.fun calls/min incl. grading.
The 16 Oct final check compares launches/graduations (unaffected) and should report the NEW schedule's drop rates
for fetches due after 15:46 separately from the old schedule's.

**Early browser extension LIVE since 15 Oct 16:41 EDT (owner OK):** read-only API inside the tracker on
127.0.0.1:8790 (GET /api/status, /api/coin/<mint>; Host must be 127.0.0.1/localhost -> else 403; DB opened read-only)
+ `extension/` (Chrome/Edge MV3, loaded unpacked by the owner -- steps in extension/README.md) showing what the
tracker knows on pump.fun and GMGN coin pages + a status pop-up. Info only: no predictions, no trading. Spec addendum,
plan and ledger (rulings, review fixes, deferred minors): docs/superpowers/{specs,plans}/2026-10-15-early-extension*.
Owner installed it (Chrome, unpacked) and confirmed ~18:00 15 Oct: "it works, i see the box".
Extension 0.3 LIVE 15 Oct 18:54 (owner: design A "Candle card" + "show actual current running coins CA"): Candle-style
card in a shadow root; pop-up "Running now" = biggest 1-hour rise (>= +20%, MC >= $10K, 1 h vol >= $2K) among the 60
busiest of today's coins (20 slots for coins seen busy in the last 30 min), fresh DexScreener prices (<= 2 calls,
cached 60 s, single-try, failures remembered 60 s, stale <= 10 min), full CA + Copy CA (says "Copy failed" on failure),
pump.fun/GMGN links, 5-min change, labelled "Already moving -- not a prediction". /api/running needs header
X-Runner-Tracker: 1. Owner reloaded the extension ~19:00 and confirmed "it works".
INCIDENT 16:36-16:41: the first restart stalled ~5 min in a DB upgrade (per-coin subquery over 227k checkpoint rows);
stopped, fixed test-first (one GROUP BY pass, 0.37 s on a live-DB copy), restarted. The spike covered the launches.
LESSON: before restarting onto new code, time `Store()` on a backup copy of the live tracker.db.

**Early spike import 15 Oct 19:11 (owner OK):** imported a snapshot of the spike's files (copied + verified first) so
their 1-minute grading window (16.5 h) isn't missed: 7,421 spike-only coins, 66,808 snapshots, 1,254 trade rows;
656 of 1,431 grading candidates still get 1-min grades, the rest 5-min. Tomorrow's switchover import continues from
the saved per-file line counts (nothing doubled). Tracker down ~1 min.

**Stage 2a (clues + dataset) BUILT 15 Oct, MERGED to master 16 Oct (dbce827, owner: "Merge it in"):**
plan + ledger (every ruling): docs/superpowers/plans/2026-10-15-stage2a-clues-dataset.md,
docs/superpowers/plans/2026-10-15-stage2a-clues-dataset-ledger.md. `tracker/features.py` (clues at T = 2/5/10 min, no
look-ahead), `tracker/context.py` (creator history, same-name buzz, bot wallets, proven wallets only after the runner's
grade existed), `tracker/dataset.py` (`python -m tracker.dataset --from 2026-10-15 --to 2026-10-16` ->
data/lab/dataset_<from>_<to>.csv.gz; read-only on the tracker's data). Build over all days so far (14-16 Oct):
76,429 rows, 25,559 coins, 38 s, 1.18 GB peak (rows are written day by day); all labels still `pending` (grades start
16 Oct evening).
Fresh review (opus) found the trade clues leaked the future: whether a coin HAS trades depends on the 10-min download
rule (busy at 10 min), and many 15 Oct downloads were cut short. Fixed: trade clues at T only for coins busy by T
(`busy_by_t`), launched after the 15 Oct 19:50 UTC schedule change (`meta_era` v2), with complete trades from launch
to T; `meta_weight` = 10 for the 1-in-10 early-fake sample, 0 for early fakes outside it. 14-15 Oct (era v1) is kept
for checks only. Also fixed: repeat bot trades kept, power-cut gzip files read safely.
Found: the launch feed sometimes reports OLD tokens as new (USDC, JUP, PUMP... 92 so far) -> label `not_new`, kept
out of tests and context. Ideas registered BEFORE results: research/HYPOTHESES.md (H1-H13, the bar, the time split,
the weights, the trade group). **Stage 2b** (the honest tests, the bar, past_alerts.csv for
the practice trader) waits for ~7 days of v2 grades, i.e. ~23 Oct.

**Owner, 16 Oct ~07:00:** while grades build up, "Build the tester" -- write the stage-2b test code (walk-forward
learn / check A / check B, the bar, paper money test, past_alerts.csv) and check it ONLY on made-up coins; no real
results are looked at until ~23 Oct; also fix the deferred review minors. Health checks: "Keep hourly" (also after the
switchover; tracker-only once the spike recorder is stopped).

**Stage 2b tester BUILT + MERGED 16 Oct (a159776; owner: "Build the tester" + "Yes, build
it"):** plan + ledger docs/superpowers/plans/2026-10-16-stage2b-tester{,-ledger}.md. Made-up coins only so far; 10 made-up runs with nothing planted: 0 false passes.
- **Code:** `tracker/money.py` (paper $50 trades), `tracker/synth.py` (made-up coins), `tracker/lab.py` (learn ->
  freeze -> check, the bar + "3+ winning coins" (owner) + a "not luck" check, lottery flag, report,
  past_alerts.csv for the practice trader). Fresh review (opus): no leaks found; fixes landed: the freeze covers the
  rules / models / its own file, H13 cut-offs from held-out learn coins, the report shows the alert share, and
  past_alerts.csv is at data/lab/ with a weight column.
- **Demo:** `python -m tracker.lab demo` -> only the planted pattern (H1) and the boosting model pass.
- **How to run on ~23 Oct:** `python -m tracker.lab learn` (builds a full dataset, refuses before 7 usable days),
  then `python -m tracker.lab check --freeze <id>`; the report is in data/lab/<id>/report.md.
  **FIRST check that stage 3 step 1 is on master** (`tracker/dataset.py` has `def row_for(`; branch `stage3`). The
  freeze fingerprints dataset.py, so merging it AFTER `learn` would make the results unusable for live alerts.
  7 usable days = coins launched 15 Oct 19:50 UTC onward + ~27 h to be graded -> ready from ~23 Oct evening (EDT).
  One-time task `solana-lab-ready-check` (Sat 24 Oct 9:37 AM) checks both and gives the owner the new-chat sentence
  (owner, 16 Oct: "Reminder, then new chat").
- **Expect:** "too few alerts" for the 1% cuts with only a week; more days fix it.

**Owner, 16 Oct ~08:00 -- Discord:** wants the tracker connected to a Discord channel **for Candle customers**, built
**after the tester** (design it with the owner first: brainstorming). Options explained: a one-way webhook (simplest)
or a full bot with commands (/coin, /running). Customer-facing rules: honest labels ("already moving -- not a
prediction"), no profit claims, prediction alerts only after an idea passes the bar; the webhook URL / bot token is a
secret kept in a local file, never in git; the tracker still never trades.

**Discord bot BUILT + MERGED 16 Oct (f1db97f; owner: "Looks right, write the spec" / "Approved, plan it" / "Yes, build
it"):** spec docs/superpowers/specs/2026-10-16-discord-bot-design.md, plan docs/superpowers/plans/2026-10-16-discord-bot.md.
- **What it does:** #basic gets one post per new Running-now coin ("Already moving -- not a prediction"); #premium gets a
  pinned "no proven callouts yet" note; posting a CA in #coin-scan gets a scan reply; anywhere else a known coin
  address is removed and the poster pointed to #coin-scan.
- **Code:** `discord_bot/` (`python -m discord_bot`, `start_discord.ps1` / `stop_discord.ps1`; data in data/discord/).
- **Waiting on the owner** (Task 6): the Discord setup in `discord_bot/README.md` -- the bot token goes in
  `discord_bot/secrets/token.txt` (owner only; git-ignored), plus config.json. Then the dry run with
  `start_discord.ps1 -TestChannel`, which only touches #bot-test and #bot-test-guard.
- **Later:** callouts with stage 3; automatic Premium via Candle account sign-in once accounts are live.

**Discord setup + checkmark gate (16 Oct evening, other account's session e8558045):**
- Owner did the Discord setup: bot "Candled BOT" in server "Candled"; token in secrets/token.txt (never read by
  Claude). config.json (git-ignored) holds the REAL names: basic = "🗣️callouts" (contains U+FE0F -- copy names from
  Discord, never type them), premium = "👑premium-callouts", coin_scan = "coin-scan", premium_role "Premium Access",
  exempt OWNER + MODERATOR, test_guard_channel "bot-test-gaur" (owner's spelling), verify {channel "verify", role
  "member"}. The owner renamed the 2nd "member" role to "member-old" and moved the bot's role above "member".
- **Checkmark gate MERGED (defc601; owner: "Yes, merge + test now"):** discord_bot/verify.py -- ✅ under the bot's
  welcome message gives "member", removing it takes it away; catch-up at start + after reconnects; self-repair; refuses
  Premium/exempt/admin-like roles. Fresh review: all findings fixed (dcd8718). Also fixed: the bot's log is UTF-8 (emoji
  channel names crashed a hidden start on this PC's cp1252).
- **#verify created** by the bot's account (owner asked; owner gave the bot Administrator -- Claude advised swapping it
  back to Manage Roles afterwards). @everyone sees it but can't post; hidden from "member".
- **DRY RUN RUNNING** (`start_discord.ps1 -TestChannel`): posts in #bot-test; the ✅ gate runs in #verify even in
  the dry run (20605fc, owner: "no check mark in the verify channel"). A real user verified at 20:27.
- **Server LOCKED 16 Oct 20:37 (owner: "Yes, lock it now")** via the bot: @everyone View Channels OFF, member ON,
  #rules visible to all, callouts/tickets members only, 🍯honeypot visible to all (owner). Unverified see only rules,
  verify, honeypot. Backup + undo: `python data/discord/lock_server.py undo data/discord/lock_backup_20261016_203758.json`
  (`... check` lists what each side sees). Owner gave the bot Administrator; Claude advised swapping back to Manage
  Roles.
- **Honeypot MERGED + live 16 Oct 20:44** (owner: "when you send messages in honeypot it kicks you"): any message in
  🍯honeypot is removed and its author kicked (never the owner, OWNER/MODERATOR, bots, webhooks); a warning note is
  posted in the channel; works in the real channel during the dry run. Setting `"honeypot"` in config.json. The bot
  can't kick roles above "Candled BOT" (Premium Access sits above it) -- logged, message still removed.
- **Server rules POSTED in #rules 16 Oct ~20:55** (session af3c0ed0; owner: "Post as written"): one bot message, two
  orange embeds (12 rules + "Stay safe": never share keys, staff never DM first, buy only on candled.wtf, not financial
  advice). Text + tool: `python data/discord/rules_post.py preview | post | update` (git-ignored, next to
  lock_server.py); `update` edits the same message (id in data/discord/rules_message.json), never repost.
- **Richer cards MERGED 16 Oct 21:00 (f719634; owner: "merge the new coin cards and restart the dry run")**: score,
  safety, tracker facts, risk flags, buy size, tracking replies, /stats (registered in the server), CA only inside
  the card. Spec docs/superpowers/specs/2026-10-16-discord-cards-design.md. Dry run restarted 21:00 on it (posts in
  #bot-test). Owner told: ~800 extra reply messages/day in callouts once live; alternative = one daily summary post.
  Owner deleted the bot's first honeypot warning (has their own) -- offer made: make the bot's warning optional.
- **Result replies show market cap, not price -- MERGED 16 Oct 21:22 (fca9c9a; owner: "change this to the MC of the
  coin not price")**: 2x/3x/5x/10x and -50% replies read "MC $14.2K → $7.0K". MC now = ref_mc x the price change
  (fixed supply, so the % is unchanged). Dry run restarted 21:22 on it. Same session
  deleted the 4 old 20:44-run test cards with the CA twice in #bot-test (owner OK); 34 older ones (18:33-20:42) remain.
- **No prices anywhere, market cap only -- MERGED 16 Oct 21:34 (36e43c0; owner: "remove the price on everything")**:
  card Market line = MC + liq + age (no price); "MC change: 5m/1h/24h"; "A $100 buy moves the market cap about x%";
  "Reference MC $x"; replies with no ref_mc show no numbers; 24 h result / /stats / not-found say market cap / market
  data. texts.price() removed; test_no_prices_anywhere guards it. Dry run restarted 21:35.
- **Honeypot = #mr-beast (owner renamed 🍯honeypot; same channel id 1556078955172331665).** The bot finds it by the
  name in config.json `"honeypot"`, so the 21:22 restart logged "honeypot=missing" (trap off 21:22-21:27). FIXED 21:27
  (owner: "point the honeypot at #mr-beast and restart"): config.json `"honeypot": "mr-beast"`, restarted, log
  "honeypot on in #mr-beast" (old warning kept, not reposted). Rename it again -> change config.json too. Note: tests/test_discord_safety.py
  needs tests/data/*.json, which `.gitignore`'s `data/` hides from git (copy in .worktrees/discord-cards/tests/data).
- **Renamed channels keep working -- MERGED 16 Oct 21:43 (9720f3b; owner: "Merge it, no restart"), LIVE since the dry
  run restart 21:48 (owner, asked twice: "Merge + restart dry run" / "Yes, restart now").** All 7 channel ids saved at
  that start (honeypot = `channel:mr-beast` -> 1556078955172331665); log clean, bot.err empty. The first time a config.json name
  matches, the channel id is remembered (state.db kv `channel:<name>`); later, a renamed channel is still used and the
  log says "#old was renamed to #new -- still using it; update ... in config.json" (checklist `=renamed`). A name match
  always wins; a deleted channel or a never-matched name -> feature OFF + "SETUP PROBLEM" line. Covers all 7 channel
  settings incl. verify.channel. 7 new tests; all 13 Discord test files pass (111). Roles: see the next line.
- **Renamed roles keep working -- MERGED 16 Oct 22:02 (de18c88; owner: "Merge + restart (Recommended)", asked in
  session 465aa6b6), LIVE in the dry run since the 22:03 restart.** Log: "roles premium=ok, MODERATOR=ok, OWNER=ok",
  "honeypot on in #mr-beast", "✅ gate on in #verify: a ✅ gives 'member'"; bot.err empty. Saved ids (state.db):
  `role:MODERATOR` 1556073858577211442, `role:OWNER` 1556073378257965076, `role:Premium Access` 1560767947436466307,
  `role:member` 1556074203780874352 (one role per name). Branch `role-ids` (6b3c65f). Same idea as the channels, for
  premium_role, exempt_roles (OWNER, MODERATOR) and verify.role: the first time a config.json role name matches, its id
  is remembered (state.db kv `role:<name>`, all ids if several share the name); later a renamed role is still used --
  mods stay exempt (also when renamed while the bot runs), the ✅ gate stays on -- and the log says "role 'X' was
  renamed to 'Y' -- still using it; in config.json change ..."; checklist adds "roles premium=ok, MODERATOR=ok, ...".
  A name match always wins; a deleted role or a never-matched name -> "SETUP PROBLEM" line (mods NOT exempt / gate
  OFF, as before). Gate safety unchanged (admin-like roles, 2 roles sharing the name -- also after a rename) plus it now
  refuses the Premium / exempt roles by id, so renaming Premium to "member" can't hand it out. 10 new tests; all 13
  Discord test files pass (121). Renaming a role no longer needs config.json changed right away.
- **Still to do for going live:** owner's OK to switch from dry run to live (`stop_discord.ps1`, then
  `start_discord.ps1` without -TestChannel): cards to 🗣️callouts, scans in #coin-scan, the CA guard everywhere.

**Stage-2 plan notes -- interface for the owner's practice trader** (message from the practice-trader session,
15 Oct; its spec: Claude Workspace\practice-trader\docs\superpowers\specs\2026-10-15-practice-trader-design.md). That
project only READS our files (tracker.db opened read-only) and paper-trades our alerts; it never writes here or trades.
- (16 Oct, stage 2b) DONE in `tracker/lab.py`: every real check writes `data/lab/<freeze id>/past_alerts.csv`
  and copies it to `data/lab/past_alerts.csv`. It has the columns below plus **`weight`** (1, or 10 for a sampled
  early fake that stands for 10 coins). Early fakes outside the sample are not in the file, so a profit estimate
  must weight rows by `weight`. The file holds only the tries that passed the bar (header only if none did).
- When the lab scores its check periods, also write `data/lab/past_alerts.csv` with columns:
  `mint, moment_min, alert_ts (unix s), score, above_bar (0/1), tracker_period (learn/checkA/checkB), model_version`.
- Live alerts (stage 3) go in an `alerts` table in tracker.db; if the names differ, note them here.
- Shared pump.fun budget: once alerts exist, the practice trader may call swap-api at <= 3 calls/min from the same IP
  (5-min pause after a 429). The tracker already uses the full ~20/min, and the edge limit is per IP -> when that starts,
  lower the tracker's PUMP_PER_MIN to ~17 (or let the practice trader read our saved trades first) so the IP total
  stays <= 20. Decide in the stage-3 plan.

### Earlier (overnight spike)
Owner, 14 Oct 2026 ~21:20 EDT: "scan solana coins ... a coin tracking bot that scans coins and tries to predict future
runners. You can take as long as you want, even months." Then: "ill be going to sleep so ask questions at 7am".

**Decisions so far (owner, 14 Oct):**
- Purpose: **"Prove it and alert me"** — record coins, test predictions honestly on unseen coins, alert the owner.
  The alert log itself is the forward test (each alert frozen at send time, graded later).
- Runner = **10x within 24 h after the alert**, measured from a price a buyer could really get a bit after the alert.

**Owner's 7 AM answers (15 Oct ~06:30):** (1) keep the recorder running, ~2-3 GB/month OK; (2) free data now; the paid
PumpPortal feed later ONLY for shortlisted coins (it is metered: 0.01 SOL per 10,000 trades after a 0.02 SOL minimum;
all busy coins would be ~2 SOL/day ~ $200/day, a ~50-coin shortlist ~ $1.50/day); (3) alerts = a card on the Candle
dashboard (ship via the usual Candle steps, see memory candle-dashboard-redesign); (4) alerts/day = "whatever passes
the bar" (no fixed count).

**Process (brainstorming skill, architectural path):** questions → approaches → design → written spec → owner review →
writing-plans. NOTHING beyond the spike recorder is built until the owner approves the design + spec.
Owner is new to coding: plain-language choices, no TODO(human) code asks. Questions wait until 7 AM.

**Running now:** `spike/recorder.py` (started 14 Oct 21:36 EDT, hidden; real pid in spike/recorder.pid; log
spike/recorder.out). Watch-only, no wallet. Restart command (PowerShell, from this folder):
`Start-Process python -ArgumentList '-u','spike\recorder.py' -WindowStyle Hidden -RedirectStandardOutput spike\recorder.out -RedirectStandardError spike\recorder.err`
(rename the old .out first). It rebuilds pending snapshots from the last 25 h of events on start.

## Data source facts (probed 14 Oct)
- PumpPortal websocket `wss://pumpportal.fun/api/data`: subscribeNewToken + subscribeMigration are FREE (creator wallet,
  initial buy, name/symbol/metadata uri, curve state). Per-coin trade streams need an API key funded with >= 0.02 SOL
  (owner's decision — Claude can't create accounts or move money).
- ~30 launches/min at night (~40k/day); only ~20% of mints end in "pump" now; all pool "pump". Migrations -> "pump-amm".
- pump.fun `swap-api.pump.fun/v2/coins/{mint}/candles?interval=1m&limit<=1000&currency=USD|SOL&createdTs=<ms>` — free
  1-min OHLCV (returns the latest `limit` candles). `/v2/coins/{mint}/trades?limit=100&cursor=0&minSolAmount=0` — free,
  newest first, `pagination.nextCursor`/`hasMore`; each trade has wallet, side, SOL, tokens, price, program, tx.
  Rate limit header says 1,000/min, BUT a Cloudflare edge rule returns 429 (HTML, Retry-After 60) after ~25 fast calls
  (22:55 test: ~48 calls in 25 s incl. the recorder). Recorder now <= 20/min (3 s gap) and logs calls-in-last-60-s
  at each 429 -> learn the real limit from recorder.out. Total pump.fun budget for ALL our scripts: assume ~20-30/min. History stays available -> features can be rebuilt
  later from trades (only the mint list must be caught live).
- pump.fun `frontend-api-v3 /coins?...` list is behind a Cloudflare bot check (403) — do NOT bypass.
- DexScreener `tokens/v1/solana/{<=30 mints}` indexes pump.fun curve pairs from minute 1 (dexId "pumpfun").
  Shared IP with Candle's bot -> recorder stays <= 15 calls/min.
- GeckoTerminal works (new_pools, pumpswap pools); slow limits — use only for checks.
- Disk: C: had 15 GB free (94% used). Recorder writes gzip; stops trade capture below 5 GB free.
- SOL ~ $104 on 14 Oct.

## Findings from the recorded data
- 22:25: 24 of 32 graduations of coins we saw launch happened AT AGE 0 s: the creator buys the whole curve
  (initialBuy 793.1M tokens, solAmount 85.005 SOL, marketCapSol 410.9) in the create tx -> instant migration to
  pump-amm. Mostly brand-copycat names (TikTok US, DeepSeek, Google Gemini, SpaceX). Treat as a separate category
  ("instant-graduation launch"): exclude from organic graduation rates; grade separately. Organic ones took 13 s-33 min.

- 22:55: trade capture works (23 coins, 22k trades) but was ~130 B/trade gz (~200 MB/day) -> dropped tx signature,
  program shortened (c=curve, a=PumpSwap), max 40 pages. Pages come NEWEST first, so a capped busy coin loses its
  EARLIEST trades (one wash-traded coin: 5,600 trades in its first 14 min). Real design: fetch trades incrementally
  from young ages (e.g. 2/5/15/30/60 min, stop at the last trade already saved) -- needed for live alerts anyway.
  Restarted 22:57 (trade queue lost; fine for a spike).

- 23:25: no 429s at 20/min. Trades now ~58 B each (gz). Busy coins (>= 50 trades in their first hour) arrive
  ~2.8/min but ~1.7/min can be fetched -> queue capped at 15, extras skipped + counted (trade_skipped_q).
  base_rate.py creates spike/pause_trades while it runs (recorder's trade capture waits), 3 s gap, leaves out
  instant-graduation launches (solAmount >= 80), writes data/base_rate_<time>.csv. Restarted 23:26.

## Overnight checklist
1. [x] Probe data sources (above).
2. [x] Spike recorder running + committed (f67d9c9). 21:55 restarted with fuller DexScreener batches (was ~5 coins
       a call, ~14 calls/min; now waits <= 20 s to fill 30) -- NEXT CHECK: confirm rows/call ~20-30 and calls/min ~3.
       Restart re-snapshots checkpoints <= 2 min overdue -> analysis must dedupe dex rows by (mint, cp), keep first.
       Measured 21:35-21:54: dex ~14 MB/day, events ~8 MB/day (gz).
       22:25 confirmed: 26.6 coins/call, ~3.3 calls/min. Launch rate varies 12-30/min (~17-40k/day).
3. [x] Research what's publicly known -> research/notes.md (speed = best public clue; predictable != profitable;
       out-of-sample collapse 0.86 -> 0.46; label from full history; ~1 in 20 alerts must 10x to break even).
4. [x] Base-rate check DONE. RUN 2 (05:25, candles for 662 candidates of 3,548 organic coins >= 3 h old, median age
       5.6 h -> lower bound; 24 h not complete): 10x after an alert at 2 min 10 coins = 1 in 350; 5 min 7 = 1 in 500;
       10 min 6 = 1 in 590; 15 min 3 = 1 in 1,200; 30 min 3; 60 min 2 = 1 in 1,800. Median time to 10x ~20 min for
       early alerts, ~3 h for later ones. 11 runner coins, 9 with trades saved. 3 of 11 were separate coins named
       "Nihilism" -> idea to register later: "name trending across new launches" clue. Results: data/base_rate_run2.txt,
       data/base_rate_20261015_0525.csv. Earlier notes: RUN 1 (01:25, 399 random organic coins >= 3 h old, candles): 215 ever traded; 10x from any
       alert moment 2-60 min: 0 of 215; 2x: 1.4% (2 min) -> random sampling wastes calls on dead coins.
       DEX SCAN (01:50, spike/dex_scan.py, no network, lower bound because snapshots miss short spikes; many coins
       < 24 h old): 10x after a 3-min alert 6 of 2,322 (0.26%, ~1 in 400); after a 10-min alert 1 of 2,275 (0.04%).
       Organic graduations 58 of 3,169 (1.8%). Output saved in data/dex_scan_0150.txt.
       NEXT (~05:30): `python spike/base_rate.py candidates 3` = candles only for candidates (graduated, busy, or
       snapshot-seen >= 2x; 512 of 3,236 at 01:50) and divide hits by ALL organic coins -> exact-ish base rate.
       Old plan for reference: Base-rate check: `python spike/base_rate.py 400 3` after ~01:30 EDT and `python spike/base_rate.py 600 6`
       after ~05:30 (script tested 21:45 on young coins; works). Also: after 22:40 confirm data/trades/ got rows
       (first coins hit 60 min ~22:37), note file sizes per hour -> MB/day; note graduations among recorded coins
       (4 of the first 178 graduated within minutes = probably insta-bundled launches; check).
5. [x] Draft design + 7 AM questions -> DESIGN-DRAFT.md (update its numbers with step 4 results).
Session jobs (15 Oct 06:00): one-shot 5f8dca26 at 07:02 asks the 7 AM questions; aac21480 hourly at :47 = recorder
health only (no questions). The old half-hourly auto-continue ce170b05 was deleted.
6. [x] Questions asked + answered (~06:30). Design parts 1-3 approved (owner: tracker NEVER trades; work only on the
       tracker; add a Chrome/Edge extension = card + extension). Spec written:
       docs/superpowers/specs/2026-10-15-solana-runner-tracker-design.md -> waiting for the owner's read/OK, then
       writing-plans (phase 1 = data foundation). NEXT: present the design in sections -> approval -> written spec
       (docs/superpowers/specs/) -> owner review -> writing-plans.
   Old note: 7 AM: tell the owner what ran overnight (recorder = spike, easy to stop/delete), ask the questions one at a
       time, present the design.
