> **Replaced on 15 Oct 2026 by `docs/superpowers/specs/2026-10-15-solana-runner-tracker-design.md`.** Kept for history.

# Solana runner scanner — DRAFT design (for the owner's review at 7 AM, 15 Oct 2026)

Status: **draft, not approved.** Only the overnight recorder (a test run, `spike/recorder.py`) exists. After you
approve this, it becomes the written spec, then a step-by-step build plan.

## What it's for (your answers, 14 Oct)
- **Prove it, then alert you.** Watch every new Solana coin, guess which will be runners, and prove the guesses
  on coins it has never seen. Alerts go to you; you decide what to do. No wallet, no money, separate from Candle.
- **Runner = 10x within 24 hours of the alert**, measured from a price you could really have bought at (a little after
  the alert, not the alert's own price).
- **Done well means:** alerted coins turn into runners far more often than ordinary coins do, on days the model never
  saw, and a simple "buy at the alert" test doesn't lose money at real prices. Until that's shown, every alert is
  labelled **unproven**.

## Why this has a chance when the 8 Oct study didn't
Candle only sees coins after they graduate and are already moving ($23K–$1M); by then the big move was usually ~30 min
from its peak. This scanner sees every coin **from its first second** (about 40,000 a day), so it can learn what
happens *before* a run. Public research agrees early "speed" is the strongest clue — but also warns that predicting a
coin will go up is not the same as profit, and that models often collapse on new weeks. The test is built for that.

## The three ways to get the data
1. **Free sources only (recommended to start).** New coins + graduations from PumpPortal's free live feed; every
   coin's trade history and 1-minute price candles from pump.fun's own (free) data; DexScreener snapshots. All tested
   tonight and working. Downside: live alerts rely on checking coins every few seconds, so they're seconds-to-a-minute
   slower than a paid stream.
2. **Paid live trade stream** (PumpPortal key funded with 0.02 SOL, about $3-4; you'd create it). Every trade arrives
   instantly → faster alerts, better entry prices. Worth it only after free data shows the predictions work.
3. **Other bots' wallet labels** (GMGN "smart money"/KOL tags). Rich but unofficial; our 6-11 Oct tests found GMGN's
   summary numbers had no edge at real prices. Use only as one extra clue, if at all.

## How it works (pieces, each with one job)
1. **Recorder** (live, always on): saves every new coin and graduation, plus DexScreener snapshots at set ages.
2. **Collector**: downloads each busy coin's trades and, after 24 h, its full 1-minute candles. Polite limits:
   pump.fun ≤ 60 requests/min (its limit is 1,000), DexScreener ≤ 15/min (shared with Candle's bot).
3. **Clue calculator** (one function used by both the research and the live scanner, so they can't disagree): from
   the trades up to a moment T it computes clues such as — how fast money came in and with how few trades; how many
   different wallets bought; how much the top buyers hold; did the creator buy / sell; launch-second buyers (snipers,
   bundles); wallets that bought earlier runners (judged only on past coins); share of trades made by bots; buy vs sell
   money; DexScreener extras (socials, website, boosts).
4. **Grader**: for every coin and decision moment, from the complete 24-hour candles: did it 10x from the buyable
   price? How fast? How deep did it dip first? Where was it at 24 h? (Full history every time, so "didn't happen" is
   never confused with "wasn't watching".)
5. **Lab**: tests ideas the honest way — rules written down before results; learn on early weeks, check on later
   weeks; a frozen model is then tested only on coins that come after it was frozen.
6. **Live scanner**: at each decision moment (coin age 2, 5, 10, 15, 30, 60 min) it scores the coin with the frozen
   model and alerts if the score clears the bar. Each alert is saved with its score and model version **before** the
   outcome is known.
7. **Scorecard**: daily — alerts sent, how many 10x'd, compared with ordinary coins at the same age, and the "buy at
   the alert" money test at real prices (fees, slippage, price moving before you can buy). Added to the morning report.

## Honest-test rules
- No calendar/date clues (that's exactly what made a 2026 study's model fall from 0.86 to a coin flip on new weeks).
- Every rule and model is frozen before it sees its test coins; results are reported for both halves of the test
  period, and big wins that come from one or two coins are called a lottery, not an edge.
- Rough bar: if alerted coins are sold at 10x and the rest lose about half, about **1 in 20 alerts must be a runner**
  just to break even before fees. The scorecard always shows this bar.

## Timeline (you said months are fine)
- Week 1: harden the recorder/collector, clue calculator, grader; first coins get their 24 h grades from day 2.
- Weeks 2-3: lab rounds on ~300,000+ coins; pick the best honest approach; freeze it.
- Week 3-4: live alerts start, labelled **unproven**; scorecard every morning.
- Month 2+: keep recording; re-learn monthly on new data (always tested on later weeks); "proven" only if the forward
  alerts pass. If nothing passes, you get that answer in plain words rather than a bot that pretends.

## Found in tonight's data
- **How rare is a runner?** Of 3,548 ordinary coins recorded overnight (full 1-minute price history, coins 3-9 h old):

  | Alert at coin age | Went 10x after it | About 1 in |
  |---|---|---|
  | 2 min | 10 | 350 |
  | 5 min | 7 | 500 |
  | 10 min | 6 | 590 |
  | 15 min | 3 | 1,200 |
  | 60 min | 2 | 1,800 |

  Early runners took ~20 min to hit 10x; later ones ~3 h. To break even (about 1 in 20 alerts a runner) the scanner
  must be roughly **20-25 times better than picking at random**. That's a high bar — the test will tell us honestly.
- 3 of the 11 runners were separate coins with the same name ("Nihilism"): when a name catches on, copies launch and
  several can run. "Is this name trending across new launches?" is an idea to test later (not proof of anything yet).
- With ~20,000-40,000 coins a day, a few days give ~100 runners to learn from; weeks give enough to test properly.
- About 3 in 4 "graduations" of coins we saw launch were **instant**: the creator bought the whole curve (85 SOL) in
  the launch transaction itself, mostly with copycat brand names. The scanner treats these as their own category so
  they don't distort the numbers.

- pump.fun's free data is **slower to fetch than advertised**: after ~25 quick requests it blocks us for a minute, so
  all our scripts together get roughly 20-30 requests a minute. Enough to research tens of thousands of coins a day
  (mostly in summary form), but tight for live alerts on every busy coin -- this is what the $3-4 live trade stream
  would fix. Busy coins' trades must be saved from their first minutes, not all at once after an hour.

## Limits to know
- Disk: target ~60-100 MB a day (2-3 GB a month); C: has ~15 GB free and there is no other drive. The recorder stops
  saving trades below 5 GB free.
- When the PC sleeps or is off, coins launched meanwhile are missed (fine for research, but no alerts then).
- Not financial advice; memecoins are mostly manipulated (wash trading, bundles, coordinated dumps), so clues that
  cost a manipulator real money are weighted over ones that are cheap to fake.

## Questions for 7 AM (one at a time)
1. Keep the overnight recorder running, and OK to use ~2-3 GB a month on C:?
2. Free data only for now (recommended), or buy the $3-4 live trade stream now?
3. Where should alerts show up — a card on the Candle dashboard, phone notifications, or both?
4. How many alerts a day would you actually look at (sets how picky the bar is)?
