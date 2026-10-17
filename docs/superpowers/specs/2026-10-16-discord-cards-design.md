# Candle Discord bot: richer coin cards, result tracking, /stats -- design (16 Oct 2026)

**Owner's ask (16 Oct ~19:00):** a friend's bot card (forwarded to #bot-test) -- "add those features on my bot", plus
"add some of your own". **Owner chose:** buy/sell pressure + market, safety checks, result tracking + /stats, and the
0-100 score with a label. Claude recommended waiting with the score until the tracker's tests (~23 Oct); the owner chose
it now. So the score is built honestly: labelled as a screen of today's public numbers (not a forecast), its rules are
written down, and /stats publishes how each score band really did, losses included.

Applies to the Running-now posts (#🗣️callouts, dry run #bot-test) and the #coin-scan replies.
Unchanged rules (spec 2026-10-16-discord-bot-design.md §2): honest labels, no profit claims, no other brands' names, no
links in bot text, the bot never trades.

## 1. The card
- **Title:** `Running now: {name} (${SYM})` / scans `{name} (${SYM})`, then ` | 🟢 STRONG 82/100`
  (🟢 STRONG >= 75, 🟡 MIXED 50-74, 🔴 WEAK < 50; embed colour to match). Score shown as `?/100 (partial)` when safety
  data is missing -- never a full score from half the facts.
- **Description:** `Screen score of today's public numbers -- not a forecast, not proof of safety.`
- **Fields:**
  1. Contract address (as now; also plain text above the card, copyable on phones).
  2. Market: `MC $47.2K | Liq $17.8K (37.6% of MC) | Price $0.0000472 | Age 15 min`.
  3. Buying pressure: `5m: 282 buys / 189 sells (60% buys) | $19.7K vol` / `1h: ...` / `Price: 5m -24% | 1h +1% | 24h +1%`
     + `Trade counts, not proof of separate people.`
  4. Why it's here (posts) / What stands out (scans): up to 6 bullets -- each fact that earned score points.
  5. Safety check: `Mint authority off ✅ | Freeze authority off ✅` / `Liquidity locked/burned: 100%` (launch-curve coins:
     `on the launch curve`) / `Top-1 / top-10 wallets: 3.2% / 21.0% (pools left out)` / `Holders: 1,030` /
     `Linked-wallet flags: 0` / `Creator holds: 0.0%` + `Wallet checks can't prove holders are separate people or rule out
     a rug.`
  6. Risk flags (§3): list, or `None found by this screen (that doesn't mean none exist).`
  7. Candle tracker (Claude's addition, data only Candle has): `Saw it launch 15 min ago | creator launched 9 coins in
     24 h | 3 other coins used this name in the last hour` (or `not seen by the tracker`).
  8. Score breakdown: `Momentum 35/40 | Market 17/25 | Safety 30/35`.
  9. Buy size (Claude's addition): `A $100 buy moves the price about 0.6%` (from liquidity; curve coins from the curve).
  10. Posts only -- Result tracking: `Reference price $0.0000472 (MC $47.2K). Replies below report 2x/3x/5x/10x, a -50%
      drop and the 24 h result. /stats shows the whole record, losses included.`
- **Footer:** posts `Already moving -- not a prediction. Not financial advice. No auto-trading.`; scans as now.
- Not added: clickable website/X links and data-source names (brand rule; launchers set their own links -> scam risk).
  `Website yes / Socials 2` stays in scans.

## 2. The score (first version; every rule is listed so anyone can check it)
- **Momentum /40:** buy share 5m >= 60% 15 · >= 55% 10 · >= 50% 5. Volume pace (5m vol x 12 / 1h vol) >= 2.0 15 ·
  >= 1.3 10 · >= 1.0 5. Trades in 5m >= 300 10 · >= 100 6 · >= 30 3.
- **Market /25:** liquidity / MC >= 25% 10 · >= 15% 6 · >= 8% 3. MC $20K-$2M 8 · $10K-$20K 4. 1h volume / MC >= 50% 7 ·
  >= 20% 4.
- **Safety /35:** mint authority off 8. Freeze authority off 8. Liquidity locked/burned >= 95% or on the launch curve 6.
  Top-10 (pools left out) <= 25% 8 · <= 40% 4. Linked-wallet flags 0: 5 · 1-3: 2.
- Missing numbers earn 0 for that rule; missing safety data -> "partial".
- These weights are a first guess. /stats shows every band's real record; once the tracker's tests (~23 Oct) find what
  actually predicts, the weights are replaced by tested ones (owner OK first).

## 3. Risk flags
Under 10 min old · sells > buys in the last 5 min · up > 300% in 1 h (late) · liquidity < 5% of MC · top-10 > 40% ·
one non-pool wallet > 10% · creator still holds > 5% · mint or freeze authority on · linked wallets flagged · the safety
source's own "danger" risks · (tracker) creator launched >= 5 coins in 24 h · (tracker) >= 3 other coins with this name
or ticker in the last hour (copycat).

## 4. Result tracking (posts only)
- When Discord accepts a post: save mint, channel id, message id, time, reference price + MC, score, band (state.db).
- Every 5 minutes: one batched price check (<= 30 coins per call; own budget 6 calls/min; a busy round is skipped).
- Replies under the post, once each: 2x, 3x, 5x, 10x vs the reference price; down 50%; and at 24 h the result
  (`24 h result: -62% (best seen: +40%)`), then tracking stops. No price for a check: skipped; at 24 h "no price data".
- Prices are checked every 5 minutes, so short spikes between checks are missed -- said in /stats.
- Dry run: replies in #bot-test only (where its posts are).

## 5. /stats
Slash command, private reply (only the asker sees it), any channel (dry run: #bot-test only). Last 7 days and all time:
posts · finished (24 h) · reached 2x / 5x / 10x (%) · fell 50% (%) · median 24 h result · the same per band (STRONG /
MIXED / WEAK). Every post counts; posts still under 24 h are counted separately. Footer: `Every post counts, losses
included. Prices checked every 5 minutes.` If Discord refuses the command (old invite without slash-command access):
logged as a setup problem with the fix.

## 6. Sources and budgets
- DexScreener: the existing call per post/scan already returns price, liquidity, buys/sells, volumes and price changes.
  Tracking adds <= 6 batched calls/min on its own budget (the tracker keeps its own <= 15/min).
- Safety: a free public token-safety report (one call per coin, ~0.4 s; its limit is 15 per window -> the bot uses
  <= 6/min, cached 10 min). Pools are left out of the holder figures using the report's own market accounts. If it
  fails: `Safety data unavailable right now` and the score is "partial". Its name is never shown (brand rule).
- Candle tracker: read-only from data/v1/tracker.db (like the practice trader); the tracker is not changed or restarted.

## 6b. Changes after the build (16 Oct evening: live-data check, owner, fresh review)
- Owner: no contract address line above the card; the address is inside the card in a copy box (phones can't copy
  text from inside a card -- a "Copy CA" button is the fix if members ask). Same for #coin-scan replies. Every card
  part sits on its own row.
- Live data: DexScreener has no liquidity for launch-style pools -> liquidity and the buy-size estimate come from the
  safety report (its pool sides; on the launch curve they already include the curve's built-in reserves).
- Review: price checks run every round for posts not checked for 5 minutes (6 batched calls/min = 180 coins/min);
  a check more than 15 min after the 24 h mark gives no milestones and reports the last price seen in time, saying
  the bot was offline (counted separately in /stats); /stats counts only the current post channel (dry-run posts
  stay out of the live record) and its median says how many had a price; a missing authority is "n/a", not "off";
  the partial title reads `?/100 (partial: no safety data)`; the safety source's name is a banned word.

## 7. Tests (written first)
Score rules at every boundary; partial score; flags; pools left out of holders (from a saved real report); card texts
carry the labels, no banned words, no links, within Discord's size limits; milestones fire once each; the 24 h result;
/stats maths (median, bands, unfinished posts); replies go under the original post; /stats is private; dry run stays
in #bot-test.
