# What is already known about predicting pump.fun winners (read 14 Oct 2026, overnight)

## Sources
- Marino, Naviglio, Tarantelli, Lillo (Feb 2026), "Predicting the success of new crypto-tokens: the Pump.fun case",
  https://arxiv.org/abs/2602.14860 — 655,770 tokens, Sep 2025.
- Kamat (Jul 2026), "Pump.fun Graduation Regime Windows: Survival Analysis of 832,941 Token Launches",
  https://arxiv.org/abs/2607.02823 — WITHDRAWN in Sept; post-mortem:
  https://bravenewcoin.com/insights/what-auditing-832941-pump-fun-launches-taught-me-about-memecoin-success
- "Meme Coin Factories" (2026), https://arxiv.org/abs/2609.10246 — 15M coins; manipulation classes (wash trading,
  creator obfuscation, coordinated sells, copycats, social manipulation), market-manipulation-as-a-service.
- CoinGecko lifespan study (via KuCoin news): 68.7% of pump.fun tokens make their last curve trade on launch day,
  80.4% by day 1. https://www.kucoin.com/news/flash/coingecko-analysis-68-67-of-pump-fun-tokens-stop-trading-on-launch-day
- DEXTools (2026): graduation rate fell to ~0.26% in mid-June 2026.
  https://www.dextools.io/news/pump-fun-graduation-collapse-solana-fees-2026
- Our own: Claude Workspace\research\RUNNER-REPORT.md (7,057 Candle picks), MEMECOIN-BOTS-RESEARCH.md (who profits:
  insiders' launch-block snipers, sandwich bots, platforms), new-strategy-hypotheses.md (E1 early / W1 proven wallets:
  not profitable).

## Findings that shape the design
1. **Base rate is tiny.** Graduation (~85 real SOL in the curve, ~$69K MC) = 0.2-1% of launches depending on period.
   A "10x after an alert" runner will be rarer still -> the test needs tens of thousands of coins and weeks.
2. **Speed is the strongest public signal.** Reaching a given curve level with FEW trades predicts graduation best;
   bot-dominated trading (trades sent straight to the contract, not via the website) predicts lower odds.
   Early participation by previously successful traders helps a little; top creators help but samples are tiny.
3. **Predictable is not profitable.** Marino et al.'s buy-and-hold breakeven p > (vSol/115)^2: the baseline and almost
   every conditioned curve sits BELOW breakeven (fees ignored). Our grading must include a money test at real prices,
   not only "did the score rank runners higher".
4. **Out-of-sample collapse is the normal failure.** Kamat's model: AUROC 0.86 in-sample -> 0.46 on the next 14 days
   (a calendar term that froze). Rules: no date/calendar features, freeze before testing, walk-forward, forward test.
5. **Labels must be complete (censoring).** "Didn't happen" vs "wasn't seen happening" broke Kamat's labels. We label
   from full 1-min candle history fetched after 24 h — never from what a live watcher happened to see.
6. **Manipulation is everywhere** (92% of tokens with 30+ swaps had at least one dump; wash trading and bundles are
   sold as a service). Volume / holder counts / "activity" can be faked cheaply -> prefer signals that cost the
   manipulator real money (net SOL in, distinct funded wallets, creator not selling).

## Rough break-even for the owner's alerts (plain math, before fees)
If each alerted coin is bought at the alert price and a runner is sold at 10x (+900%) while the rest average about
-50%, the alert list breaks even when about **1 in 20 alerts (5%) is a runner** (0.05 x 9 = 0.95 x 0.5). Fees,
slippage and the price moving before you can buy make the real bar higher. This is the bar the forward test reports.
