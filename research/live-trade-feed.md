# Live 2- and 5-minute trade data: which feed (16 Oct 2026, session 853d40d1)

**Owner's decision (16 Oct ~21:30 EDT): "for now stay for free. after i make enough money i will buy helius".**
So stage 3 ships free-only (2/5-min trade ideas show "not live: needs the trade feed"); Helius Developer ($49/mo,
free-plan side-by-side test first) is the chosen feed for later. Build stage 3 so the feed can be plugged in.

Why: the lab's trade ideas at 2 and 5 minutes need each coin's trades from launch to that moment. Today the tracker only
downloads them at 10 minutes (pump.fun swap-api, ~20 calls/min per IP, already ~19.7 used), so live alerts at 2/5 min
can't use trade ideas. The owner asked: "find the best one. i am willing to pay".

## Measured (read-only, 16 Oct ~21:00 EDT)
- pump.fun curve program: ~170-260 transactions/s touch it; ~42% fail; only ~1 in 5 messages is a decoded trade.
  PumpSwap: ~500 tx/s.
- Trade details ARE in plain logs: each trade has a `Program data:` line = pump.fun's TradeEvent (id bddb7fd34ee661ee,
  383 bytes now). Its front fields decode cleanly: mint, SOL, tokens, buy/sell, wallet, time, virtual reserves (price).
  Tested on 973 live trades from the public node's `logsSubscribe`; arrival ~1.7 s after the block time.
- Average logs message: ~1.4 KB. Whole curve program = ~31 GB/day (too much for a home PC and the plan).
- Young coins (tracker data, 16 Oct UTC): ~20k launches; the 1,240 busy coins had 0.46 M trades in their first 2 min,
  0.70 M in 5 min, 0.90 M in 10 min (a lower bound: big coins hit the 4,000-trade cap).
  Per-coin streams for every coin's first 10 min ~ 6 M messages/day ~ 8.5 GB/day ~ 255 GB/month.

## Options (prices from the vendors' pages, 16 Oct 2026)
| Option | Cost | Verdict |
|---|---|---|
| Helius standard websockets (`logsSubscribe` per young coin) | Free plan 1M credits/mo; Developer $49/mo = 10M credits, 150 connections x 1,000 subs; streaming 20 credits/MB uncompressed (since May 2026); getTransaction / getSignaturesForAddress 1 credit | **Best fit.** ~255 GB/mo = ~5.1M credits + backfill ~0.6M -> fits Developer with ~2x headroom; free plan is enough for a 2-3 day test |
| PumpPortal `subscribeTokenTrade` | 0.01 SOL per 10,000 trades; one connection | Every coin from launch = ~1 SOL/day. Shortlist-only misses the early trades the clues need |
| Yellowstone gRPC (Chainstack $49 plan + $49/stream, Shyft ~$199, Solana Tracker ~$247, Helius LaserStream on $499 Business) | $98-499/mo | Built for trading firms; more set-up (gRPC), no gain for 2/5-min alerts |
| Helius Enhanced websockets (one sub for many coins, failed txs filtered) | Professional $999/mo | Too expensive |
| Public Solana node (`api.mainnet-beta.solana.com`) | Free | Worked in the test, but "not for production", no promises; keep as a possible backup |

## Design notes for the build (if chosen)
- Subscribe `logsSubscribe {"mentions": [mint]}` when PumpPortal's create event arrives; drop at 10 min (or once the
  coin can't be scored). Commitment "confirmed". Ping every minute (10-minute idle timeout), reconnect + resubscribe.
- Trades that landed before the subscription (same-block snipers) are fetched once at scoring time for scored coins
  only: `getSignaturesForAddress(mint, before=<first streamed signature>)` + `getTransaction` for the missing ones.
- Decode TradeEvent (curve) and PumpSwap's buy/sell events into the same row as `trades.save_trades`
  `[ts, wallet_id, side, sol, tokens, price_sol, program, slot_key]`.
- Proof before use: run side by side with the existing 10-minute pump.fun grab for 2-3 days; it must match >= 99% of
  trades (wallet, side, SOL). Keep a sample of 10-minute grabs running forever as a canary (pump.fun can change the
  event layout). A mismatch or outage = no 2/5-min trade alerts, and the status says why.
- The key is the owner's: they sign up, paste the key into `secrets/helius_key.txt` (git-ignored); Claude never sees it
  in chat. Autoscaling OFF so the bill can't grow past the plan.

## Test collector (built 18 Oct, switched OFF until the owner starts the 2-3 day test)
- `tracker/tradefeed.py`: a separate process (no tracker restart, not part of the tracker or the live alerts). Reads new
  coins from tracker.db read-only, one `logsSubscribe` per coin for its first 10 min (1 connection, <= 1,000 subs,
  <= 5 requests/s, ping each minute, reconnect + resubscribe), decodes the curve TradeEvent (only lines logged by the
  pump.fun program itself) and writes `data/helius-test/livetrades/` + `windows/` (the minutes really streamed),
  `gaps/` (a lost connection: from its last sign of life -- a message, an answered ping -- to when the loss was
  noticed; a clock jump over 15 s = the PC slept: every connection is let go as of the last reading before it),
  `stats.jsonl` (counters each minute) and `usage.json` (this month's credit estimate: 20 per MB, sent + received).
  Stops itself at 800,000 credits this month (`HELIUS_CREDIT_BUDGET`). The key never reaches the screen or files.
- Decode checked 18 Oct on real data: the logs' TradeEvent for an older coin equals pump.fun's own trade list exactly
  (SOL, tokens, price after the trade, wallet, side, time). The logs don't carry the position in the block, so
  `slot_key` = slot + arrival order inside the slot.
- To start (Claude does this when the owner says go): set `HELIUS_TEST_ON = True` in tracker/config.py, then
  `python -m tracker.tradefeed check` (1 credit) and `python -m tracker.tradefeed run --hours 72` in its own window.
  Stop early: Ctrl+C or create `data/helius-test/STOP`.
- Judge it with `python tools/helius_compare.py [--save]`: share of the 10-minute downloads' curve trades also streamed
  (wallet, side, SOL within 0.1%, block time within 10 s, closest pairs first; goal >= 99%), trades before the stream
  started, arrival lag, credits a day. Trades in the collector's gaps or the tracker's PC-sleep gaps aren't judged.
  Not covered yet: PumpSwap events after graduation, and the backfill of same-block snipers.

Sources: helius.dev/pricing; helius.dev/docs/billing/credits.md; helius.dev/blog/laserstream-websockets;
helius.dev/docs/billing/rate-limits; chainstack.com/pricing; pumpportal.fun/data-api/real-time (metered trades);
chainstack.com/learn/compare/best-yellowstone-grpc-providers-solana-2026; rpcfast.com/blog/best-solana-grpc-providers.
