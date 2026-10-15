# Solana runner tracker — design spec

Date: 15 Oct 2026. Status: **approved in conversation (parts 1-3), awaiting the owner's read of this document.**
Replaces `DESIGN-DRAFT.md`. Folder: `C:\Users\sai\Claude Workspace\solana-scanner\` (own git repo).

## 1. In one paragraph (for the owner)
A watch-only tracker that records every new Solana coin from its first second, learns which early signs come before
a 10x, and alerts you on a Candle dashboard card and a browser extension when a young coin passes a bar that was
proven on days the model never saw. **It never trades** and has no wallet. Every alert is saved before its outcome is
known and graded 24 hours later, so the scorecard is honest. If nothing passes the bar, it says so.

## 2. Decisions (owner, 14-15 Oct 2026)
| Topic | Decision |
|---|---|
| Purpose | Prove it, then alert. The alert log is the live (forward) test. |
| Runner | 10x within 24 h after the alert, from the price ~1 minute after the alert. |
| Trading | **None.** The tracker never trades and is not connected to Candle's trading. Work on the tracker only. |
| Recorder | Keep it running; ~2-3 GB of disk a month is OK. |
| Data | Free sources now. Paid PumpPortal trade feed later, **only for a shortlist** (~$1-2/day; the owner funds it). |
| Alerts | A card on the owner's Candle dashboard **and** a Chrome/Edge extension on the PC. |
| Alerts per day | No fixed number: every coin that passes the bar. |

## 3. What already exists (overnight spike, 14-15 Oct)
`spike/recorder.py` (running), `spike/base_rate.py`, `spike/dex_scan.py`; data in `data/`. Findings that shape this
design (details in PROGRESS.md):
- ~12-30 launches/min (~17-40k/day). About 3 in 4 "graduations" of coins seen at launch are **instant** (creator buys
  the whole 85-SOL curve in the launch transaction, mostly copycat brand names) — a separate category.
- Base rate (3,548 organic coins, candles): 10x after an alert at 2 min ~1 in 350; 5 min ~1 in 500; 10 min ~1 in 590;
  15-30 min ~1 in 1,200; 60 min ~1 in 1,800. Early runners hit 10x in ~20 min, later ones in ~3 h.
- pump.fun's free API blocks for 60 s after ~25 fast calls (header claims 1,000/min): **all tracker requests to
  pump.fun share one limiter at <= 20/min**, obeying Retry-After.
- pump.fun returns trades newest-first, so busy coins' trades must be saved incrementally from their first minutes.
- Busy coins average ~300 trades in their first 10 min (mostly bots); the paid feed for all of them would cost ~$200/day.
- Public research: early "speed" is the best clue; predictable is not the same as profitable; models often collapse on
  new weeks; labels must come from complete history. See `research/notes.md`.

## 4. Scope
**In:** pump.fun launches on Solana (incl. coins after they graduate to PumpSwap); recording, trade saving, clues,
grading, lab, frozen model, live alerts, local read-only API, Candle dashboard card (owner-only), browser extension
(unpacked, owner-only), scorecard lines for the morning report, health checks.
**Out:** any trading, wallets or keys; other launchpads (LetsBonk, etc. — maybe later); customer distribution of the
card or extension; paid data before the shortlist phase; date/calendar features.

## 5. Architecture
One long-running Python process, `tracker.py` (replaces the spike recorder once it matches its features), plus
offline lab scripts. Pieces (each a module with one job, testable on its own):

| Module | Job | Depends on |
|---|---|---|
| `feed.py` | PumpPortal websocket (free `subscribeNewToken`, `subscribeMigration`); reconnects; one connection | websockets |
| `limiter.py` | One shared token-bucket limiter per host: pump.fun <= 20/min, DexScreener <= 15/min; Retry-After; priority queue (live > grading > backfill) | — |
| `store.py` | SQLite `tracker.db` (coins, checkpoints done, alerts, grades, model registry, wallet ids) + gzip day files for bulky raw data | sqlite3 |
| `snapshots.py` | DexScreener batches (<= 30 mints) at ages 1, 2, 3, 5, 10, 15, 30, 60, 120, 240, 480, 1440 min; dead coins stop after 60 min | limiter, store |
| `trades.py` | Incremental trade saver: at ages 2, 5, 10, 15, 30, 60 min, for coins whose latest snapshot shows life (gate below), fetch newest-first pages until reaching the last saved trade | limiter, store |
| `features.py` | **Pure** clue calculator `features(coin, trades_until_T, snapshot_until_T, context_until_T) -> dict`; same code in lab and live | — |
| `context.py` | Rolling knowledge built only from the past: wallets that were early buyers in graded runners, creators' past launches, name/ticker launch counts, bot-like wallets | store |
| `grader.py` | After a coin is 24 h old: 1-minute candles for candidate coins -> grades per decision moment; weekly random audit of non-candidates | limiter, store |
| `scanner.py` | Live: at each decision moment, score with the frozen model; write an alert if score >= bar | features, model |
| `api.py` | Read-only JSON on `127.0.0.1:8790` (port checked free at build): status, alerts, coin score, scorecard | store |
| `lab/` | Dataset builder, registered hypotheses, walk-forward evaluation, freezing | features, grader output |
| `extension/` | Chrome/Edge Manifest V3 extension | api |
| Candle card | Small owner-only card in Candle's `dashboard.py` (bot repo), filled from the tracker API | api |

**Changed 15 Oct (owner, after the side-by-side mid-check and a review):** fetching at 2/5/10/15/30/60 min overloaded
pump.fun's budget (39-100% of fetches expired). Now:
- **10 min, one full grab** (the coin's whole history from launch, newest-first pages, 40-page cap) for coins with
  >= 30 trades in the last 5 min, organic graduates, and a fixed **1-in-10 sample of "early fakes"** (`peak_m5`, the
  busiest 5-min count seen in any snapshot, reached 30 but the coin is quiet at 10 min).
- **60 min top-up** only for coins still busy (>= 30 trades/5 min) or organic graduates still trading.
- **Copycat instant-graduation coins are never trade-fetched** (still recorded and graded from candles).
- A failed grab is retried a minute later until its deadline. Each saved fetch records why (busy/graduated/sample).
- Budget (replay of 6,960 coins at 21.7 launches/min): ~19.7 pump.fun calls/min incl. grading; under load the
  60-min top-ups drop first (grading always runs first).
- Known limits: coins with > 4,000 trades by 10 min keep only their newest 4,000 (row `complete:false` -> the lab
  treats their launch-second clues as missing). Live 2-5 min data for alerts comes from the paid shortlist feed (stage 3).
- Grading caveat (section 8): early fakes outside the sample are never trade-saved, so unless they graduate or show
  2x in snapshots they are not graded; the lab treats them as **unlabeled** (not "did not run") and uses the graded
  sample to stand for them.

**Trade-saver gate** (keeps pump.fun <= 20/min): see the 15 Oct change above (gate = 30 trades in the last 5 min,
set from the overnight runners). Thresholds are settings; the lab measures how many runners the gate would have
missed (target: < 10% of runners missed; widen if more).

**Instant-graduation launches** (create with `solAmount >= 80` or migration within 5 s of creation): recorded and
graded, flagged `instant=1`, excluded from organic base rates; the model may treat them as their own category.

## 6. Data and storage
- Raw, per UTC day, gzip JSONL: `events/`, `snapshots/`, `trades/` (wallets stored as integer ids from the
  `wallets` table — they're ~2/3 of a trade's size), `candles/`.
- `tracker.db` (SQLite, WAL): coins, schedule state (so a restart loses nothing), grades, alerts, models.
- Budget: <= 3 GB a month. Safety stops: below 5 GB free, stop saving trades/candles and show a warning in status.
- The spike's files stay readable; a one-time importer brings them into the new layout.

## 7. Clues (first registered set; the lab may add more, always registered before testing)
All computed only from information available at moment T:
- **Curve & speed:** SOL in the curve, market cap (SOL), price multiple since launch; seconds to reach 5/10/20/40 SOL;
  trades per SOL raised (fewer trades per SOL = stronger, per published research).
- **Participation:** distinct buyers/sellers, buy/sell counts, net SOL in during the last 1 and 3 min.
- **Concentration:** share held by the top 1/5/10 buyers (bought minus sold).
- **Creator:** initial buy (SOL), has the creator sold, creator's earlier launches and how they did (graded only).
- **Snipers & bundles:** buys in the launch second / first 2 s, their SOL and share.
- **Bots:** share of trades from wallets trading many coins in the last hour.
- **Proven wallets:** buyers who were early buyers of past graded runners (strictly before T).
- **Name buzz:** launches with the same normalized name/ticker in the last 1 h / 6 h; is a same-name coin already up.
- **DexScreener extras:** socials, website, boosts, image.
- **Never:** date, hour, weekday or anything calendar-based.
A built-in check proves no look-ahead: features at T computed from all saved trades must equal features computed from
trades cut at T.

## 8. Grading
- Decision moments T = 2, 5, 10, 15, 30, 60 min. Alertable = traded at least once by T.
- Entry = close of the 1-minute candle at T+1 min (in SOL). Peak = highest high from T+1 min to 24 h after launch.
- **Runner = peak >= 10 x entry.** Also stored: minutes to 10x, deepest dip before the peak, price at 24 h, graduated.
- Candidates graded with candles: graduated, trade-saved, or seen >= 2x across snapshots; everyone else = not a runner.
  Weekly audit: 200 random non-candidates graded with candles; if > 1 is a runner, the candidate rule is widened.
- Candle download must cover launch -> +24 h (1,440 one-minute candles; the API returns <= 1,000 per call): verify the
  API's paging at build time; fall back to 5-minute candles for the tail.

## 9. Lab and "the bar"
- `research/HYPOTHESES.md`: every rule/model written down before results.
- Time split by launch time: learn (first ~60% of days) -> check A (next ~20%) -> check B (last ~20%). Models tried:
  simple rules, logistic regression, gradient boosting (scikit-learn). Metrics: share of runners in the top 1% /
  0.1% / above threshold, compared with the base rate at the same moment.
- **Paper money test** (grading only, never trading): buy at the entry price with pump.fun's current fees (looked up at
  build time) and curve slippage for a $50 buy, sell at 10x or at the 24 h price (0 if dead/unsellable).
- **The bar** = a score threshold that, on BOTH check A and check B, gives >= 1 runner in 20 alerts (with >= 30
  alerts in each) AND a paper test that doesn't lose money. If the top 2 coins make more than half of the paper
  profit, it's flagged **lottery** on the card. No passing threshold -> **no alerts** and the card says so.
- Freezing: model file + bar + clue-code version + git commit + time, stored in `tracker.db`. Only coins launched
  after the freeze count for the live test.
- Monthly re-learn: a new model replaces the old only if it beats it on the most recent unseen month.

## 10. Live alerts and status
- At each decision moment for coins passing the gate, `scanner.py` fetches fresh trades (younger coins first),
  computes clues, scores; score >= bar -> alert row (coin, moment, score, model version, top 3 reasons in plain
  words, reference price, time). Never edited afterwards except for its 24 h grade.
- Status: **Nothing has passed the bar yet** / **Unproven** (< 200 graded alerts, or below the bar) / **Proven**
  (>= 200 graded alerts with >= 1 in 20 runners and no paper loss; goes back to Unproven if the latest 200 fall short).
- Top 3 reasons: the clues pushing the score up most (method fixed in the lab, e.g. logistic contributions), shown
  with plain templates ("money came in fast with few trades").

## 11. What the owner sees
- **Candle card "Runner radar"** (owner's dashboard only; hidden if the tracker isn't running): status line; today's
  alerts (coin, age at alert, score, 3 reasons, price at alert, best since, runner ✓/✗ after 24 h); scorecard (alerts
  graded, runners, hit rate vs 1-in-20 bar, ordinary coins' rate for the same moments, paper test). Candle's dashboard
  server reads the tracker API, so the iPhone home-screen app shows it too. Shipped with Candle's usual safe steps
  (worktree, merge main first, restart dashboard.py only). No profit claims.
- **Extension** (Chrome/Edge, loaded unpacked from `extension/`): toolbar badge with new alerts, pop-up list, desktop
  notifications (polls the API every 30 s), and a score box on coin pages (pump.fun, DexScreener, GMGN); DexScreener
  pages use pair addresses, which the tracker maps to coins.
- **Morning report:** a few scorecard lines (API endpoint `/api/scorecard?format=text`).

## 12. Operation
- `start_tracker.ps1` / `stop_tracker.ps1` (hidden process, pid file, log rotation like Candle's parts); status line
  every 10 min; restart rebuilds its schedule from `tracker.db`.
- Health: the session's hourly check, plus a line in `WATCHDOG.md` and `AFTER-RESTART.md` so the Candle watchdog and
  the after-restart steps include the tracker.
- When the PC sleeps or is off, launches are missed: grading marks those hours as gaps; no alerts then.

## 13. Testing
Plain test scripts in `tests/` (run all with `python tests/run_all.py`), written before the code they test:
features on hand-made trade lists (incl. the look-ahead check), grading on synthetic candles, limiter timing and
Retry-After, schedule recovery after restart, store round-trips, API responses, instant-graduation flagging.
Live checks: the tracker runs alongside the spike for a day and their coin counts must agree within 1%.

## 14. Phases (each becomes its own step-by-step plan)
1. **Data foundation** (week 1): limiter, store, feed, snapshots, incremental trade saver, grader, importer,
   start/stop scripts, tests. Replace the spike once counts match.
2. **Clues + lab** (weeks 2-3): features, context, dataset builder, hypotheses, walk-forward, bar, freeze.
3. **Live alerts + Candle card** (weeks 3-4): scanner, API, card, scorecard.
4. **Extension.**
5. **Later:** paid shortlist feed (owner funds ~$1-2/day), monthly re-learn, morning-report lines.

## 15. Risks
Free APIs can change or block (pump.fun edge rule, PumpPortal); the PC sleeping causes gaps; models can overfit
(guarded by registered tests, two unseen checks, frozen live test); disk is tight (guards above); memecoins are heavily
manipulated (prefer clues that cost a manipulator real money). Not financial advice.
