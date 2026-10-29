# pump.fun swap-api v2 is gone (410 since 28 Oct 2026 03:06 EDT): replacement research

29 Oct 2026, session 853d40d1: 5 source agents tested candidates live from the server (read-only), then a judge compared them. Raw per-source evidence: sources.json (same folder).

# Judge's verdict: replacing pump.fun's dead trades and candles endpoints

Recommendation: switch the tracker to pump.fun's own new website API (frontend-api-v3.pump.fun) for both trades and candles, and backfill every coin since 27 Oct with it. Keep Jupiter's candle endpoint ready as a backup. You don't need to pay for anything.

**My own spot check** (29 Oct, from the server, 3 calls, on one coin that graduated the instant it launched, G1WDsf…, 35 minutes old):
- pump.fun new candles: worked, 36 one-minute bars starting at the launch minute, data source "indexed", rate-limit header of 600 a minute.
- pump.fun new trades, oldest first: worked, 100 trades starting at the creation second, both curve and PumpSwap trades, none flagged `late` or `isBackfill`.
- Jupiter charts: worked, 35 bars starting at the launch minute. Its closing prices were within 1% of pump.fun's on 26 of 35 minutes.

The script is at `~/tmp/research-judge/spot.py` on the server. No repo file, service or secret was touched.

## 1. Ranked table

| # | Source | Trades? | Candles? | Free? | Quality vs old pump.fun data | Backfill since 27 Oct | Effort |
|---|---|---|---|---|---|---|---|
| 1 | **pump.fun frontend-api-v3** `/trades/{chain}/{mint}`, `/candles/{chain}/{mint}` | **Yes.** Full trade list, curve and PumpSwap. 5,530 of 5,530 saved trades identical. | **Yes.** 1m and 5m in SOL from launch. The tracker's own grader gave the same runner label on 42 of 42 grades (7 coins). | Yes. No key. Header says 600 calls a minute, undocumented. | **Best.** Same company as the old data, so lab models stay comparable across 28 Oct. About 98% of candle prices within 1%. The first bar opens at the first trade, not the launch price. | **Yes, both.** Trades by paging from the launch. Candles by paging back in time; 1m history checked complete on a coin 10 days old. | Half a day to a day, plus the backfill job (~25-35k calls). |
| 2 | **PumpApi** free live stream + hourly archive | **Yes.** 99.86% of saved trades matched (using the per-trader wallet field); prices exact. | **Yes.** We build them from the trades. They match the old candles as well as pump.fun's own trade list did (about 84% within 1%, 90% within 5%). | Yes. One connection per server. | Very good, and independent of pump.fun. | **Yes.** Archive goes back to 18 Apr. Only 1 hour was actually downloaded; full backfill means streaming ~38 GB. | 1-2 days, plus a new server service. |
| 3 | **Jupiter** website backend (charts and trades) | **Partly.** Leaves out the creator's launch buy and some bot trades on PumpSwap. Only 30 trades per page (3.3x the calls). | **Yes.** Same runner label on 78 of 78 grades (13 coins). One call covers a whole day. | Yes, but undocumented. Limit unknown (60 a minute for 40 s was fine). | Candles about 1% from old; trades not identical. | Candles yes (back to 16 Oct). Trades yes, by jumping to a point in time. | Candles about half a day. Trades about a day, plus re-checking the trade clues. |
| 4 | **GeckoTerminal** | **No.** Only the newest 300 trades. | Yes, with holes. 1 coin in 8 had a 15-minute gap. One coin's prices were 2x off old pump.fun, while Jupiter agrees with old pump.fun there. | Yes, but really only about 5 calls a minute per IP, shared with the Candle bot. | Good on most coins. 30 of 30 runner flags matched, but 6 of those only by luck. | Candles yes (14 days back). | About a day, plus a new "history has a gap" rule. |
| 5 | **Helius** (desk study only, no calls made) | Works in principle, but unproven live. | Bonding curve only. There is no PumpSwap decoder, and 79% of runners graduate to PumpSwap. | **No.** About 7.6M credits a month against 1M free, so Developer at $49/month. | Exact on the curve (221 of 228 matched earlier). | Yes (archival), about 0.5-1.2M credits. | 2-4 days, plus writing the PumpSwap decoder. |

Two things to know when reading the "quality" column:
- The old pump.fun candles had their own mistakes: a flat price after migration on one coin and a roughly 100x wrong level on another. So "matches the old data" is not perfect truth.
- GeckoTerminal's 2x gap on GLdCa2 is unresolved, but Jupiter and the old pump.fun data agree with each other on that coin. GeckoTerminal is the odd one out.

## 2. Recommended plan

**Part A: switch the live tracker to pump.fun's new API for both trades and candles.**
- **Why:** it is the only source shown to give identical trades. Because it comes from the same company, the 10/60-minute trade clues and runner labels stay comparable across the 28 Oct break.
- **How:** keep today's method (1-minute candles to hour 15, 5-minute after). That is the combination that reproduced 42 of 42 labels.
- **Main risk:** it is an undocumented internal API and could disappear without warning, as the old one did.
- **Smaller risks:**
  - What happens when we hit the rate limit has not been tested.
  - The server's IP is shared. candle-collect already calls frontend-api-v3 for the newest-coins list, so the tracker would share that host and its limit.

What must be checked before switching over:
1. **Trades complete at the 10-minute mark.** Download a busy coin's trades live at 10 minutes, download the same window again an hour later, and require the same count. Log how many trades are flagged `late` or `isBackfill`.
2. **A bigger re-grade test.** Re-grade 200-300 coins graded 15-27 Oct, using the saved candles in `data/v1/candles/*.jsonl.gz`. Require about 99% or more identical runner labels and identical non-standard-curve flags. Look closely at borderline 8-12x coins.
3. **Lab and practice clues unchanged.** Rebuild the tracker's trade order key (`slot_key`) from the new block, transaction, event and leg numbers. Then recompute the clues from new-API trades for the 27 Oct coins whose trades were saved, and compare them to the clues from the saved trades.
4. **Candle paging stops at the launch.** The new API returns at most 300 bars per call. Paging must reliably stop at the launch minute, and the busiest coins must not hit a page cap.
5. **Errors are retried, never graded.** Treat these as "retry later", not "no data":
   - an answer whose data source is not "indexed"
   - an `X-Degraded` header
   - a 503 or 429
   - a 410 or 404

   Never give a coin a label from partial data.

**Part B: backfill since 27 Oct, using the same API.**
- **Order:**
  1. First download trades, oldest first from launch, cut at launch +10 minutes and +60 minutes. Only for coins that passed the 10-minute download rule; the DexScreener snapshots it needs were still recorded during the outage.
  2. That gives those coins saved trades again, so the candidate check counts them again. Today only about 684 candidates showed up on 28 Oct, against a normal ~1,500.
  3. Then grade, with 1-minute candles to launch +15 h and 5-minute candles to +25.5 h.
- **Scope:**
  - Grades are missing for coins launched from about 27 Oct 05:36 UTC.
  - Trades are missing for coins launched from about 28 Oct 06:55 UTC.
- **Size:** about 25-35k calls.
- **Mark the rows:** tag backfilled rows so the lab can include or leave them out.
- **Main risk:** we don't know how long 1-minute history is kept beyond the ~10 days verified. Finish within the week.

**Part C: cheap insurance (no new service).**
- **Jupiter candle backup:** put Jupiter's chart endpoint in the grader as a second candle source behind a config switch, about half a day of work. It also works as a daily check: grade a sample both ways and compare.
- **Last-resort backfill:** if both pump.fun and Jupiter break, the PumpApi archive can still backfill trades and candles. Nothing needs to be built for that now.
- **Endpoint watch:** a daily check that alerts on 410, 404 or 403 from the endpoints.
- **Helius:** stays on the free plan, used only by the miss check.

## 3. What the owner must decide

- **Option 1 (recommended): free and fastest.**
  - Move to pump.fun's new address for trades and candles, add the Jupiter backup switch, and backfill from 27 Oct.
  - Cost: $0. About a day of work plus the validation runs.
  - Data lost: almost nothing, if the backfill finishes within about a week. The only things lost for good are live-only: alerts and practice decisions that should have happened during 28-30 Oct. They can be replayed afterwards, but they did not happen at the time.
  - Downside: it could break again without notice.
- **Option 2: free and independent of pump.fun.**
  - Build the PumpApi stream service (1-2 days) and backfill from its archive (~38 GB of downloads).
  - It survives pump.fun changing its API again, but it depends on one small third party, and the live stream has only been tested from the laptop, not the server.
  - It is better kept as the plan if Option 1 breaks.
- **Option 3: paid safety net.**
  - Helius Developer at $49/month, plus 2-4 days to write a PumpSwap decoder.
  - Only worth it if both free routes fail.
- **Timing decisions:**
  - **Backfill pace:** 20 calls a minute takes about a day; 60 a minute takes about 8 hours. The header allows 600, but the IP is shared with candle-collect and the Candle bot.
  - **Fri 30 Oct 6 AM lab test:** it would run with about 2.5 days of coins still ungraded, from 27 Oct onward. Postpone it until the backfill is done, or let it run on data up to 27 Oct only.

## 4. Gaps: what no report verified, but the plan depends on

1. Whether the new API's trades are complete when downloaded live at exactly 10 minutes. Every trade match so far was a later download of 27 Oct coins, and the `late` and `isBackfill` flags suggest trades can show up late.
2. What the new API does when the rate limit is hit, and whether the 600/min limit is per IP, shared with candle-collect.
3. How long the new API keeps 1-minute history beyond 10 days. Only the site's code says the second-level candles are kept 7 days, and nobody tested how long the 1-minute candles last. This sets the backfill deadline.
4. Test size. The new API was re-graded on only 7 coins (42 grades, about 4 runners). There is no large test of borderline or non-standard coins.
5. Nobody recomputed the lab and practice clues from new-API trades; only the raw trades were compared. Building the order key from the new block, transaction, event and leg numbers is unverified (I saw a leg-number field that no report mentions).
6. Whether "price in SOL" is correct for coins traded against something other than SOL (about 4-6% of coins: USDC and others). Untested on all sources.
7. That re-picking candidates after the backfill brings back the normal ~1,500 a day.
8. Backfilled trades see every trade, while a live download at 10 minutes may miss late ones. This is a small bias; tag the backfilled rows.
9. Backup sources:
   - Jupiter's sustained rate limit is untested.
   - PumpApi: only one archive hour was downloaded, the live stream was never tested from the server, and we don't know how long the archive is kept.
   - Helius: no calls were made, and the PumpSwap decoder does not exist.
10. GLdCa2: GeckoTerminal is 2x off while old pump.fun and Jupiter agree. Unexplained, though GeckoTerminal is not in the plan.
