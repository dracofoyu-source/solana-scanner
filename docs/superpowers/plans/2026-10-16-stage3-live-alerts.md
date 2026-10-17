# Stage 3: live alerts + the Candle "Runner radar" card (plan; owner said "Yes, build it" on 16 Oct)

Written 16 Oct 2026 by session 853d40d1 after the owner chose "Alerts + dashboard card" next. Design source: the approved
spec `docs/superpowers/specs/2026-10-15-solana-runner-tracker-design.md` sections 9-11 (live alerts, status, what the
owner sees). Nothing here trades: the tracker never trades and holds no wallet.

## Goal
When an idea that passed the lab's honest test (the bar, on days it never saw) fires on a NEW coin, record an alert
before its outcome is known, show it on the owner's Candle dashboard (and the extension), grade it 24 h later, and keep
an honest scorecard. If nothing passed the bar, there are no alerts and every screen says so.

## The one hard constraint (why the plan looks like this)
- The lab's trade-based ideas (H1-H9 and the H13 models) at **2 and 5 minutes** use trade lists the tracker downloads
  later, at **10 minutes**. Live, those lists don't exist at 2 or 5 minutes, and the free pump.fun budget (~20 calls/min,
  already ~19.7 used) can't fetch them on time.
- So a live alert may only fire when its inputs are really available at the alert time. A try whose data isn't there
  on time is shown as "not live: needs the 2-minute trade feed", never run late. (Running it late and grading it as if
  on time would flatter the scorecard.)
- What is available on time for free: snapshot + creator/name ideas (H10-H12) at 2, 5 and 10 minutes, and trade-based
  ideas at 10 minutes (right after the 10-minute grab lands, ~10.7-11 min).
- **Owner decision 1 (16 Oct ~21:30): free-only for now.** Research (`research/live-trade-feed.md`): the best paid
  feed is Helius standard websockets (`logsSubscribe` per new coin, ~255 GB/month = about half of the $49 Developer
  plan; PumpPortal pay-per-trade would cost ~1 SOL/day). Owner: "after i make enough money i will buy helius" -> keep
  the trade-data input pluggable so a Helius feed can be added later without touching the lab code.

## Global rules
- Same code in the lab and live: one per-coin row builder used by both (Task 1), and the freeze's clue-code
  fingerprint must match before anything alerts. A mismatch = no alerts, status says why.
- An alert row is written before its outcome is known and never edited except to add its grade.
- Grade from the ACTUAL alert time: entry = the price a minute after the alert (grader.grade with the real age).
- No profit claims anywhere. "Running now" stays labelled "already moving, not a prediction".
- Owner-only: the card shows only where the tracker runs (like the Stocks tab); nothing reaches customers.
- Polite budgets unchanged; live scoring makes NO extra pump.fun calls in the free mode.
- Tests first; a fresh review before any merge; restarts only with the owner's OK (time `Store()` on a DB copy first:
  the new table is a DB upgrade, lesson of 15 Oct).

## Tasks
1. **Shared row builder (must land BEFORE the ~23 Oct `learn` run).** Move the per-coin, per-moment part of
   `dataset.build_dataset` into `dataset.row_for(coin, trades, fetches, snaps, ctx, moment, ...)` and make the batch
   build call it. Test: the batch output is byte-identical before/after on synthetic + a copy of real days. Reason:
   the freeze fingerprints `features.py`, `context.py` and `dataset.py`; changing them after the freeze would make the
   23 Oct results unusable live.
2. **Live context.** A `LiveContext` kept in the tracker process: rebuilt at start from tracker.db + saved files within
   bounded windows (creator history and runners' early buyers from all days; names 6 h; trades 1 h for bot wallets),
   then fed as launches, downloads and grades arrive. Same `context.Context` class, so the same facts at the same times.
   Measure start time and memory on a copy of the real data (limit: < 60 s, < 500 MB).
   **Design (16 Oct ~23:00, after step 1 merged)** -- `tracker/live_context.py`, no tracker-process change yet (the
   store hooks + main-loop wiring come with step 4):
   - Two unchanged `Context` objects. `k` answers the per-creator / per-name counts: launches go in at once (feed_launch),
     graduations when they happen, runners' creators at their grade time; its answers are time-filtered, so a coin can
     be asked about at any later moment, and an old token is taken back out (its launch, name and graduation) as soon
     as a snapshot or download shows it is old. `w` holds the downloaded trades (feed_trades, after the old check) and
     is advanced in launch order as coins arrive: each young coin keeps a frozen copy of the bot wallets at its launch.
     Proven wallets are kept as wallet -> when proven (from feed_runner's own early-buyer rule), and a row asks only
     about the coin's own buyers. So `known` = exactly what the lab's Context.at() gave, and scoring order is free.
   - Rows: `row_for` at 2 and 5 min (free mode: snapshot / creator / name clues), and at 10 min once the 10-minute
     download landed or was settled (or its deadline passed). Each row carries its due time; step 4 decides "on time".
   - Rebuild at start from tracker.db + day files cut at `now`, with a cache (`data/v1/live/cache.json`) of finished
     days: old tokens (the lab's own is_old on all their data) and runners' early buyers. Only the last 2 days are
     re-read at each start.
   - Proof: (a) the fixture replay matches the lab (as in step 1's test); (b) a simulated live run over a frozen copy of
     the real data gives the lab's rows (documented skew: an old token seen old only later); (c) rebuild at time X then
     carrying on gives the same rows as never stopping; (d) start time + memory on the real copy.
   **Built 17 Oct (branch stage3-live).** Real copy, one full day: 59,351 rows vs the full lab, 0 missing, 3 differ
   (one old token). Rebuild ~50 s, +80 MB. Two more lab look-aheads fixed on the way (must merge before the freeze):
   creator with no wallet id (NO_WALLET_ID) and trades dated by the download they first appeared in.
   **For step 4 (wiring into the tracker), from the step-2 review:**
   - Hook events in `store` (append "trades"/"snapshots", mark_migrated, put_grade, finish for trades age 10) into a
     queue; the main loop drains it into LiveContext. Rebuild in a background thread: under the store lock flush +
     install the hook + take `now`, then rebuild(now) from files, then apply queued events with time > now.
   - Pass `settled` (young coins whose 10-min trade checkpoint is done/skipped/dropped) to rebuild; call
     `settled(mint, 10)` when the store finishes such a checkpoint without a download.
   - `store.mark_migrated` overwrites `migrated` with the LAST migrate event; live sees the first. Change it to
     `COALESCE(migrated, ?)` at the step-4 restart (4 coins have migrated < created: old tokens only). store.py is not
     fingerprinted.
   - Pass the store's own wallet lookup (thread-safe) as wallet_id. Scoring runs in the main loop only.
3. **Alerts table + live tries.** *Design (17 Oct ~01:00):* `tracker/alerts.py` = AlertBook in its own SQLite file
   `data/v1/alerts.db` (no tracker.db upgrade): UNIQUE(mint, try, freeze), triggers refuse any edit of a written alert
   (only the grade, once) and any delete; daily counters (scored / fired / not live / late). `tracker/live_tries.py` =
   LiveTries: reads `data/lab/live.json` (`python -m tracker.live_tries choose --freeze <id> [--tries ...]` writes it,
   passing tries only), verifies the freeze (file sha in lab_log, a check event, chosen tries in its `passed`, rules /
   clue-code / model fingerprints, not synthetic) -- any mismatch = no alerts + a plain reason; applies each try with
   lab.py's own group / alert_mask / model_scores; trade-group tries at 2 / 5 min are "not live: needs the trade feed"
   in free mode; plain-words reasons (one template per idea, top 3 clues for the logistic model, "model score" for
   boosting). Proof: lab demo on made-up coins -> live evaluation fires on exactly the coins past_alerts.csv marks.
   *Built 17 Oct (branch stage3-alerts) + review fixes:* the lab now reads its dataset with exact floats
   (`lab.read_dataset`, round_trip -- pandas' fast parser changed ~40% of values in the last digit, which could flip a
   tie between a frozen threshold and a live value); the clue fingerprint also covers the config values the clues use
   (TRADE_GATE_M5_TXNS, TRADE_AGES_MIN, EARLY_FAKE_SAMPLE_PCT, GRADE_GIVE_UP_H); freezes record library versions and
   check/live refuse other ones; live compares the freeze with the code the process RUNS (hashed at start) and refuses
   after a merge without a restart; live.json records the live code's hash.
   **For step 4:** refuse alerts that come too late after T (the lab's paper test enters at T; a 10-minute row can be
   ready up to ~29 min after launch) and count them as "late"; scored counts = rows in the try's group.
   **Owner question for later:** when a newer lab check exists, the older chosen freeze stays live (the status says a
   newer check exists) until the owner chooses again.
   Original line: `alerts(id, mint, try_id, freeze_id, moment_min, alert_ts, age_s, score, threshold,
   reasons, ref_price_sol, ref_mc_usd, sol_usd, grade fields...)` and `live.json` (which freeze, which passing tries
   are live: the owner chooses after 23 Oct; empty = "nothing has passed the bar yet").
4. **Scanner.** *Design (17 Oct ~03:40, owner: "start step 4 ... Ask me before restarting the tracker"):*
   - `store.py`: `listen(fn)` = under the store lock flush the day-file buffer, add the listener, return `now` (so the
     files hold everything before `now` and the listener gets everything after). Events: "launch" (add_coin inserted),
     "migrate" (only the FIRST migrate: `migrated = COALESCE(migrated, ?)`), "snapshots" / "trades" / "candles"
     (append), "grade" (put_grade), "settled" (finish of a trade checkpoint). A listener never breaks the store.
   - `tracker/scanner.py` = LiveRunner: the listener only queues events; the main loop drains them into LiveContext,
     asks `due(now)`, skips old tokens and instant coins (the lab never tested them) and rows later than
     LIVE_MAX_LATE_S after T (counted "late"), evaluates LiveTries, writes alerts (AlertBook) with reasons and the
     price / market cap at T, logs each alert, keeps daily counters. Start: listen -> rebuild(now, settled checkpoints)
     in a background thread -> then drain. A runner grade (runner, not audit) -> a loader thread reads that coin's
     downloads from its two day files (only lines naming the coin are parsed) -> `lc.runner` at the 5-minute candle
     fetch time (the lab's grade time). live.json reloaded when it changes and every 5 min. Anything that raises
     switches the live part off (status "off: reason") -- recording never stops.
   - `main.py`: Tracker(live=True) from `__main__`; status line gets `live=...`; STOP closes it.
   Original line: At 2/5/10 min per coin (from the existing snapshot schedule) and right after a 10-minute grab: build
   the row, run each live try's frozen rule (`lab.alert_mask` / frozen model), write one alert per coin per try (the
   first moment that fires). Reasons in plain words (one template per idea; the top 3 clues for the logistic model;
   "model score" for boosting). Not-on-time tries counted as "too late, skipped". Old tokens (`is_old`) never alert.
5. **Grading + scorecard.** Alerted coins become grading candidates; their grade uses the real alert age. Scorecard:
   alerts graded, runners, hit rate against the base rate at the same moments, $50 paper test (money.py), lottery
   flag. Status: "Nothing has passed the bar yet" / "Unproven" (< 200 graded alerts or below the bar) / "Proven"
   (>= 200 graded, >= 1 in 20, paper test not losing, not lottery; back to Unproven if the latest 200 fall short).
   *Built 17 Oct (46fdf7f) + review fixes (8904f33):* `tracker/alert_grader.py` grades each alert ~25.5 h after launch
   from its REAL alert time (the lab's grade rule; the tracker's own 1-minute/5-minute candle fetches, else ONE coarse
   5-minute fetch of its own when the tracker's grading job is finished/skipped/given up -- read from its checkpoint);
   "no price data" ($50 lost) only after the give-up time AND 3 failed tries of its own; one bad coin never stops the
   others. `tracker/scorecard.py`: an idea = (freeze, try) -- never mixed across freezes; Proven = >= 200 graded and
   the bar on all, on the latest 200 AND on the older and newer half separately (two separate periods, as in the lab);
   no-data alerts are in every part; the luck limit is 0.05 / number of live ideas.
   Follow-ups (not blocking): the base rate is the freeze's learn period -- a same-days base from tracker.db grades
   would make the luck test track market changes (review M3); "not alertable" alerts are counted and shown, not judged.
6. **API.** `/api/alerts` (recent + today's, with grades), `/api/scorecard` and `/api/scorecard?format=text` (one line
   for the morning report). Same Host / read-only rules as today. *17 Oct:* the scorecard is kept 30 s; odd inputs and
   damaged lab files get an answer (500, never a dropped connection); `/api/status` adds `"live": {"on", "ideas", "text"}` for
   the Radar tab.
7. **Candle dashboard "Runner radar"** (bot repo, own worktree, test copy on 8797, ships with the owner's OK by
   restarting only dashboard.py): status line; today's alerts (coin, age at alert, which idea, 3 reasons, price at
   alert, best since, runner yes/no after 24 h); the scorecard; "Running now" (labelled not a prediction); a tracker
   health line. Read server-side from the tracker API, so the iPhone app shows it too. Works at 375 px.
   **Owner decision 2 (16 Oct): its own "Radar" tab next to Stocks.**
   *Built 17 Oct in Downloads\candle-radar (branch radar-tab, 1ac153a + 9d88b5a): `/api/radar` (5 s cache) passes on
   the tracker's status/scorecard/alerts/running list; no tracker folder -> no tab; one view at a time with Stocks;
   checked on a test copy with a made-up tracker and with the real one (desktop + 375 px). Ships by restarting only
   dashboard.py.*
8. **Extension:** a badge with new alerts and a desktop notification (polls /api/alerts every 30 s). The owner reloads
   the unpacked extension once.
9. **Wiring:** WATCHDOG.md section 3 + the hourly check's prompt (alerts check), the daily report task (scorecard
   line), AFTER-RESTART.md, PROGRESS.md, README; a note for the Discord bot (its #premium callouts can read
   /api/alerts later; not built here).
10. **Rollout:** full suite, fresh review + fixes, owner OK, timed tracker restart, dashboard ship, then a first check
    with synthetic "live tries" on a test copy so the owner sees the card working before real alerts exist.

## After ~23 Oct (not part of this build)
- The owner picks which passing tries go live (default: all that passed).
- If a 2- or 5-minute trade idea passed: decide on the paid shortlist feed (decision 1 again, with real numbers).
- The practice trader's phase 3 reads the `alerts` table.

## Order and timing
Task 1 first (before 23 Oct), then 2-6 (tracker side), 7-8 (screens), 9-10. Each task test-first; one fresh review at
the end of the tracker side and one after the screens.
