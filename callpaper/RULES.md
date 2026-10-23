# Callout paper trader (Part 2): locked rules

Written Fri 23 Oct 2026 ~07:45 Toronto, before the program was built or run. Owner's answers are in
`docs/superpowers/plans/2026-10-22-callout-predict-and-buy-PLAN.md`:
- "A, plus B and C watched";
- $1,000 pretend start;
- pass = 300+ closed trades, never below $900, ending above $1,000.

**PAPER ONLY.** No wallet, no keys, nothing is ever signed or sent. Real money needs a pass AND the owner's yes in
chat. **Bug rule:** if the code doesn't do what this file says, only that is fixed and the test restarts from zero
(old records kept and reported). Any other change is a new test.

## 1. What it buys
- Every Discord callout in the **live channel** (`tracked.channel = 1560778973020160010`, the bot's state.db, read
  only) posted after the program first started. No back-fill.
- One trade per post. A coin that already has an open trade isn't bought again ("already open").
- **Buy at a real Jupiter quote** (`lite-api.jup.ag/swap/v1/quote`, its `outAmount`), SOL -> coin, taken at least 5 s
  after the post time. A failed quote is retried every ~5 s.
  - If no quote can be taken within 60 s of the post, the post is "missed" (counted, never bought late).
- **Size:** $10 at the SOL price measured when the program first starts (1 SOL -> USDC Jupiter quote). It stays fixed
  for the whole test.
- **The test counts in SOL**, so SOL's own price swings don't decide it. Dollars are shown at that starting SOL price.

## 2. Costs
- Jupiter's quote already includes pool fees and price impact.
- Plus 0.0002 SOL network + priority fee per transaction (buy and sell), the practice-trader's fee.
- The token-account deposit comes back when the coin is sold, so it isn't counted.

## 3. Watching and selling
- Each open trade gets a sell quote (coin -> SOL, all its coins) at most every 60 s. The trade checked longest ago
  goes first.
- **Quote budget:** at most 24 Jupiter quotes a minute in total, shared. A busy minute means slower checks, like a
  real bot on the same budget.
- `value` = sell quote SOL - 0.0002. `r` = value / (trade size + 0.0002). `best r` = the highest `r` seen at a check.

| Rule | Sells when (checked at every quote) |
|---|---|
| **A (judged)** | `r` <= 0.70 (stop -30%); OR `best r` >= 1.5 and `r` <= 0.70 x `best r` (trail 30% after +50%); OR held 4 h |
| B (watched) | `r` >= 1.5 (take +50%); OR `r` <= 0.70; OR held 60 min |
| C (watched) | held 5 min |

- **Fills:** when a rule triggers, the sale fills at a FRESH sell quote taken at least 3 s later (retried every ~5 s).
- **No route:** an open trade that gets no successful sell quote for 30 min in a row is closed at 0 for every rule
  still holding it.

## 4. Money and the verdict (Rule A only)
- Start: $1,000 in SOL at the starting SOL price. A buy needs Rule A's cash >= size + fee; otherwise it's skipped as
  "no cash" (the same buys are used for B and C).
- **Balance** = cash + every open trade's latest value (cost until its first check). It is re-counted after every
  quote.
- **FAILED:** Rule A's balance is ever below $900. New buys stop at once; open trades finish by their rules (records
  only).
- **Judged when Rule A's 300th trade closes:**
  - **PASSED** = never below $900 AND balance above $1,000;
  - otherwise **NOT PASSED (no profit)**.
  - Either way, new buys stop.
- B and C have their own $1,000 books (profit and loss only). They are information, never used to pick a winner.

## 5. Where it runs
- Only on the server: `python -m callpaper run` from `~/candle/solana-scanner`. It refuses to run on Windows (all
  Candle parts run on the server since 19 Oct).
- Records go to `data/callpaper/paper.db`, the status to `data/callpaper/status.json`.
- Starting it needs the owner's OK.

## 7. Amendments made BEFORE the first start (23 Oct 2026, after the pre-start review; owner's answers in chat)
These replace the matching sentences above. No pretend trade existed yet.
1. **No route (owner: "Only real 'can't sell'").** An open trade is closed at 0 only after Jupiter has ANSWERED
   "can't sell" for 30 min in a row.
   - "Can't sell" = an HTTP 4xx answer with an `errorCode` (e.g. `TOKEN_NOT_TRADABLE`, `COULD_NOT_FIND_ANY_ROUTE`), or
     an outAmount of 0.
   - Outages, timeouts, 5xx, 429 rate-limit waits and answers without an errorCode never count; neither does time the
     program is stopped (the 30 min clock is moved forward by the downtime at a restart).
   - A successful sell quote resets the clock.
2. **Quote budget (owner: "16 a minute").** At most 16 Jupiter quotes in any 60 s and at most 3 in any 10 s, because
   Jupiter's free limit (~5 per ~11 s per server) is shared with the paper bot's Solana prices and the dashboard.
3. **Post time.** The post time is when Discord published the message (the time inside its message id), never
   earlier than the bot's own record. The bot stamps the moment it started preparing the post, ~1 s (up to ~12 s)
   before the real post. The 5 s / 60 s buy timing uses it. Which posts count ("posted after the program first
   started") still goes by the bot's record.
4. **Order of work (code only, no rule change).**
   - A sale's FIRST fill attempt goes before checks.
   - Later retries of a failed fill share the queue with checks, the one waiting longest first, so coins that can't be
     sold can't freeze every other trade's checks.
   - New buys stop the moment any verdict is set, even within the same step.

## 6. Checked later, offline (information only)
Every 50th buy is re-priced by the practice-trader's pump.fun engine from the coin's own trades, to show how close
Jupiter's quotes are to real fills.
