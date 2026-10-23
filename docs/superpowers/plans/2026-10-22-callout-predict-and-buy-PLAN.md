# Callout predictions + Candle buying the callouts: plan (DRAFT, waiting for the owner's OK)

Written Thu 22 Oct 2026 evening (Toronto). Nothing is built yet. Nothing on the server or in Discord changes until
the owner approves each step that needs it.

---

## What I checked first (facts that shape the plan)

1. **The Thursday 6 AM lab test never ran.** The scheduled task started at 06:00 and stopped 3 seconds later because
   this Claude account had hit its weekly usage limit. No test happened, no alerts went live. (It needs a new time: a
   separate decision, not part of this plan.)
2. **Practice predictions so far:** P1 (20 Oct): 66 picks graded, 2 ran 10x (3% vs 0.4% by chance) but its $50 paper
   test is **-$1,140**. P2 (21 Oct): 38 graded, 0 runners, **-$1,092**. P3 (made this morning): 44 picks, none graded
   yet. Lesson: "better than chance" and "makes money" are two different tests, and both must be checked.
3. **The research's "4 in 10 reach 2x" counted the single highest candle.** Your "held on 2 candles" rule will give
   lower numbers. I re-measure the baseline with your rule before comparing anything to it.
4. **Most callouts are posted ~6 minutes after launch** (half before 5.7 min), so "24 h after the post" ends about when
   the tracker fetches the coin's last candles. Posts per day lately: ~150-190, all at $25K+.
5. **The practice-trader project already has a pump.fun price engine** checked against real trades (median gap
   0.006%). Part 2 can use it as a second check on the real quotes.
6. **The friend link (view.candled.wtf) lets the Radar tab's data through.** So the predictions get their own
   owner-only data feed, which the friend link blocks, and a test proves it.
7. **The callout research folder isn't saved in git yet.** I save a copy first (restore point), without touching
   another chat's unsaved extension edits.

---

## PART 1: predict how high the market cap goes (practice only)

### What each callout gets (logged, owner only)
- **Chances the top reaches 2x, 5x, 10x** within 24 h of the post. "Top" = the best price **held on 2 candles in a
  row** (the runner grade's exact rule, including its cap on dust candles), measured from **pump.fun's price at the
  moment of the post**.
- **A likely-top range**: the middle half of what happened to similar past posts, shown as market cap
  (e.g. "likely top $40K-$90K").
- **The drop**: the chance it falls **-50% before it rises +50%** ("dump first"), plus the typical deepest dip.
  (Lows use the same 2-candle rule, so a single dust print can't fake a crash either.)
- **How sure**: High / Medium / Low, from how many similar past posts back the guess and how the prediction has done
  so far.

### What it may use (no look-ahead)
- Only what the bot knew when it posted: market cap, coin age, 1-hour rise, 5-minute change, 1-hour volume,
  liquidity, buys vs sells, bundle %, holder count, already graduated or not, the 1-10 rating.
- **Old posts:** the closest record made **before** the post, never after.
- **New posts:** the bot writes down every number it saw at the moment it posted (a small change; customers see
  nothing different). **Owner said yes (23 Oct)**: build and test it first, then ask for the one bot restart's time.
  Then live predictions use exactly what the bot saw. Part 2's paper trader reads the same record.

### How it learns and how it's tested (rules written BEFORE any result is looked at)
1. I write the rules and the pass bar into a file and save it in git. The git time stamp proves it came first.
2. **Learn** on the older two-thirds of posts at $25K+. **Test once** on the newest third, which is never looked at
   while building.
3. Three contenders, judged on the learn part only:
   - (a) the **dumb baseline**: every post gets the average chances;
   - (b) a **simple table**: average by market-cap band x coin-age band;
   - (c) a **small statistics model** (logistic regression) on ~10 of the numbers above.
   The best of (b) and (c) on the learn part goes to the test. One shot: no tuning after the test.
4. If it passes the test: **freeze it** and run it live in practice. Every new post gets a prediction the moment it's
   posted. Each one is graded 24 h later, and the scorecard shows in an owner-only box in the Radar tab.

### The pass bar (owner chose "Looser: 2x only", 22 Oct)
**The gate is the 2x chance.** It must pass ALL of these, first on the held-back old posts, then again on at least
200 new live posts:
1. **It beats the average at 2x.** On a fair score that punishes confident wrong guesses (the "Brier score"), it must
   beat "every post gets the average", by more than luck (95% sure).
2. **Its 2x numbers are honest.** When it says about 40%, between 30% and 50% really happen (checked in 5 groups).
3. **It really separates posts.** The quarter of posts it likes best reach 2x at least 1.5 times as often as the
   quarter it likes least. This must hold in BOTH the older and newer half.

**Every other piece is shown to the owner always, and to customers only if it passes its own check** (owner's rule:
no unproven predictions to customers). Until then, customers see the plain average or nothing.
- **Dump-first chance:** the same checks 1-3, with "dumps first less often" for the posts it likes best.
- **Likely-top range:** honest only if it contains the real top for 40-60% of posts.
- **5x and 10x are too rare to prove** with this much data (maybe ~10 coins hit 10x in 300 posts). Each passes on its
  own or shows as the plain average ("rare: about N in 100").
- **If the 2x gate fails, I tell you plainly: "it can't beat the average"**, and nothing goes to customers.

### Customers
Only after it passes BOTH tests AND you say yes in chat (a separate OK, plus a bot restart).

---

## PART 2: Candle buys the callouts (outline: starts once Part 1 is judged)
**Owner, 22 Oct: if the 2x prediction FAILS, Part 2 still runs on PAPER with fixed exit rules written in advance**
(no prediction used to pick or sell). Real money still needs the -10% rule AND the owner's yes either way. If the
prediction PASSES, it picks which callouts to buy and where to sell.

1. **Paper first**: a small new server program. For each callout it pretends to buy **$10** on the practice wallet.
   The buy price is a **real Jupiter swap quote** taken ~5 seconds after the post. Jupiter routes through both the
   pump.fun curve and PumpSwap, the same idea as the KyberSwap quotes that fixed Candle on 9 Oct. Sells use real sell
   quotes. Every cost is counted: pump.fun's 1.25% fee (PumpSwap fees after graduation), the Solana network fee, and
   the token-account deposit. No DexScreener prices. The practice-trader engine re-checks a sample.
2. **Exit rules written down before testing**: take profit, stop, max hold. The Part 1 prediction picks which
   callouts to buy and where to sell.
3. **Pass bar = the strategy validation's -10% rule**: the balance never drops below 90% of the start. If it fails, I
   tell you and stop.
4. **Real money only after your yes in chat**: a new Solana wallet (key in the key store, never in chat), a small size
   per trade, a daily loss limit and an off switch. Today the server refuses Live trading by design, so allowing it
   for Solana is its own decision at that point.
- The details (exact exit rules, how often to check prices) are questions for when Part 1 passes.

---

## PART 2 paper plan (DRAFT 23 Oct; Part 1 failed, owner chose "Plan Part 2 paper")
Nothing is built until the owner approves the exit rules and the money rules below.

**What it does (plain words)**
- One small new program on the server, its own service. **Starting it needs the owner's OK.** It reads the bot's list
  of posts (read-only). It needs no bot change and no bot restart, and customers see nothing.
- **Buying:** within ~5 seconds of each new callout, it asks Jupiter "how many coins would 0.05 SOL (~$10) buy right
  now?". That real quote (pool fee and price impact included) is the pretend buy. No DexScreener prices.
- **Selling:** about once a minute it asks Jupiter "how much SOL would selling them all give?". When an exit rule
  triggers, a fresh quote a few seconds later is the pretend sale, like a real bot's delay.
- **Every callout is bought** (Part 1 failed, so there's no prediction to pick with).
- **Costs counted:** Jupiter's quote (pool fee + price impact: 1-2% on a $10 buy in today's 3 checks), the Solana
  network fee, and a small priority fee per transaction.
- **Rate limit:** Jupiter's free quote service allows ~5 requests every few seconds. The program shares that budget
  and checks the oldest open trades first.
- **Check (fixed in advance):** every ~50th trade is re-priced by the practice-trader's pump.fun engine from the
  coin's own trades.

**Exit rules (to be locked before the first pretend buy)**
- **Rule A (main): stop at -30%.** Once it has been up +50%, sell when it falls 30% from its best. Sell whatever is
  still open at 4 hours. This was the least-bad habit in the 19 Oct sell study (`research\SELL-HABITS.md`).
- **Owner, 23 Oct: "A, plus B and C watched".** Only Rule A is judged by the money rules. B and C run on the same
  buys for learning only (their own pretend balances, never used to pick a winner afterwards):
  - B "quick +50%": sell everything at +50%, stop -30%, max 60 minutes.
  - C "5-minute exit": sell after 5 minutes whatever happens.

**Money rules**
- **Pretend start: $1,000** (owner, 23 Oct), so $10 = 1% per trade, like the strategy validation's sizing. The -10%
  line is $900.
- **Balance** = cash + open trades valued at real sell quotes. It is checked after every price check.
- **Fail = the balance is ever below $900:** the program stops and I tell you.
- **Pass = 300+ closed trades (~2-3 days), never below $900, AND ending above $1,000** (owner approved, 23 Oct).
- **Real money only after a pass AND the owner's yes in chat** (a new Solana wallet, small size, daily loss limit, off
  switch; the server refuses Live today, so that is its own decision).

**Honest odds for Part 2.** The 19 Oct sell study bought "hot" coins like these with no prediction. **Every exit rule
lost money**; the best lost ~3.5% a trade. At $10 x ~150 callouts a day that is ~-$50 a day, so the $900 line could
break in about 2 days. The paper run is how we find out for sure, at no cost.

## Honest odds
Everything tried in the last week has failed to make money: the 19 Oct lab run, practice P1/P2, the 23 YouTube rules,
and the strategy validation. The 1-10 rating barely separates posts. My guess: the prediction beats the average **a
little** on 2x and dump-first (market cap, age and crowding showed real but small signals), and 5x/10x can't be
proven yet. Even if Part 1 passes, $10 trades lose ~3% to fees, plus the dumps. Part 2 may well fail the -10% rule.
The plan is built so a "no" is found out cheaply and early.

## Rough timeline (if every step passes)
- Day 1: save the restore point, write and lock the rules, build and run the held-back test. You get the result the
  same day.
- Days 2-4: live practice until 200 new posts are graded (~150 posts a day, each graded 24 h later).
- ~27-28 Oct at the earliest: your decision on customer posts. Part 2's paper run starts after that and needs its
  own days.

## Things that need your OK along the way (nothing happens without it)
- One Discord bot restart, so it records the numbers it saw at each post.
- Starting one new server program (the callout predictor). It restarts nothing else.
- One dashboard restart, for the owner-only predictions box.
- Customer posts: only after both tests pass.
- Part 2: starting the paper trader, and later real money (each a separate yes).

## How I work
Worktree, tests first, restore points before every change. I never restart the tracker, the bot or anything on the
server, and never change what customers see, without your OK.
