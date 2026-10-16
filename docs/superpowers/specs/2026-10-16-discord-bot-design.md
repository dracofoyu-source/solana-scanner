# Discord bot for Candle customers — design (16 Oct 2026)

Part of the Solana runner tracker project; this is sub-project 1 of 3 (see "Later" below). Watch-only like everything
here: the bot never trades, holds no wallet or keys, and touches no money.

## 1. What the owner asked for (16 Oct, in order)
- A Discord channel for **Candle customers**, built **after the tester** (done 16 Oct).
- **Two channels:** a **basic** one and a **premium** one with "premium callouts".
  - **Basic is free for anyone in the server** (it works as advertising for Candle).
  - **Premium is for paid Candle plans only** (not free trials).
- **Tiers:** "Strict vs looser". Both tiers post only callouts from ideas that **passed the honest test**:
  - premium gets the strictest passing cut;
  - basic gets a looser passing cut, plus the Running-now list.
- **Running now:** "A post per new coin".
- **#coin-scan:** when someone posts a coin's contract address (CA), the bot replies with that coin's info. Posting a
  CA anywhere else is not allowed: "the bot only lets users post coins in a specific channel ... Coin scan
  (separate from the bot's coin scan channel)".
- **Linking a subscription to Discord:** "C: Candle account sign-in" -- customers sign in on candled.wtf and press
  "Connect Discord". Built in order: **bot first** (this spec), then the website + app linking once Candle accounts
  are switched on.
- The owner already has a Discord server.
- The design was approved in three parts (16 Oct). In the last part, `/coin` was dropped: posting a CA in #coin-scan
  does the same job.

## 2. Rules that bind every part
- **Honest labels everywhere.**
  - Running-now posts and scans say **"Already moving -- not a prediction. Not financial advice."** /
    **"Information, not a prediction. Not financial advice."**
  - No profit claims, ever. Callouts appear only after an idea passed the bar in `research/HYPOTHESES.md`.
- **Candle brand rule:** no other brands' names or links in posts (no GMGN, pump.fun, DexScreener links). A post shows
  the coin's address, never a link to another site.
- **Secrets:**
  - The bot token lives only in `discord_bot/secrets/token.txt`; that folder is git-ignored and the owner pastes the
    token in. The token is never printed, logged or committed.
  - If the token is missing or wrong, the bot refuses to start with a plain message.
- **The tracker comes first.**
  - The bot only reads the tracker's local API (127.0.0.1:8790, read-only), so it can't slow or break the tracker.
  - Its own outside calls (DexScreener) have their own small budget.
- **No date / hour clues, no trading, nothing that sends money.**

## 3. Where it runs
- **A separate program**, `python -m discord_bot`, in the solana-scanner folder.
  - Started and stopped like the tracker: `start_discord.ps1` / `stop_discord.ps1`.
  - Pid in `data/discord/bot.pid`; log in `data/discord/bot.out`, with a status line every 10 minutes.
  - Small state file `data/discord/state.db` (SQLite) for posted coins and counters.
- **On the owner's PC**, next to the tracker, so it is offline when the PC is off or asleep.
- **Moving to an always-on rented server (VPS)** is a later option, for the tracker and the bot together, and only
  after a one-day test that pump.fun, DexScreener and PumpPortal all work from it. Some sites are stricter with cloud
  servers.
- **Library:** discord.py 2.x (pip).
- **Config:** `discord_bot/config.json`, not secret. It holds channel names or ids for `basic`, `premium` and
  `coin-scan`, the Premium role, and the exempt admin / mod roles. The bot checks them at start and says plainly what
  is missing.
- **Discord settings for the owner** (one-time, click-by-click steps in the README):
  - create the bot application;
  - switch on the **Message Content** intent (needed to spot addresses in messages);
  - invite the bot with View Channels, Send Messages, Embed Links, Read Message History and **Manage Messages**
    (needed to remove CAs posted outside #coin-scan);
  - make `#basic` and `#premium` read-only for members, `#coin-scan` open, and premium visible only to the Premium role.

## 4. #basic (free, everyone)
- **Running-now posts:**
  - **Source:** the tracker's `/api/running`, polled every 60 s. It uses the extension's rule: the biggest 1-hour rise
    among today's busy coins, at least +20% in 1 h, market cap at least $10K, 1-h volume at least $2K, top 10.
  - **What triggers a post:** a coin's first appearance on that list.
  - **A post (one embed):** name and ticker; the contract address as copyable text; 1-hour change; market cap;
    1-hour volume; age; graduated yes/no; and the label "Already moving -- not a prediction. Not financial advice."
- **Flood guards:**
  - a coin is posted at most once per 24 h;
  - at most one post every 2 minutes; extra coins wait in a queue;
  - a queued coin older than 15 minutes is dropped (old news on a fast coin misleads);
  - after a restart, coins posted in the last 24 h (from `state.db`) are not posted again.
- **Basic-tier callouts** (looser passing cut) come with stage 3 (live alerts): the bot will read the tracker's future
  `alerts` table. Until then there is a pinned note.

## 5. #premium (paid plans only)
- **Strict-tier callouts only,** from ideas that passed the bar. Each callout will show the idea's real test record
  (alerts, runners, hit rate vs base rate, the lottery warning if any). Posting them comes with stage 3.
- **Until then, a pinned note:** "No proven callouts yet. The tracker's honest tests start ~23 Oct; we only post
  callouts that passed them."
- **The Premium role:** for now the owner gives it by hand. Automatic giving and removing comes with sub-project 2
  (below); the bot side is built then.

## 6. #coin-scan (everyone)
- **Spotting addresses:**
  - The bot reads messages in #coin-scan and finds Solana addresses: base58, 32-44 characters, up to 3 per message.
  - It replies to the message with one embed per coin.
- **What a scan shows:**
  - **Live market data from DexScreener:** name, ticker, market cap, liquidity, 1-h volume, 5-min and 1-h change,
    age, and whether it has socials / a website.
  - **What the tracker knows (`/api/coin/<mint>`):** whether the tracker saw it launch; whether it graduated and
    when; how busy it has been; whether it's an old token rather than a new launch.
  - **Not shown:** grades or "this coin ran" outcomes. A scan is information, not a scorecard.
  - **Always** the label "Information, not a prediction. Not financial advice."
- **If the address is unknown everywhere:** "Not a coin I can find (it may be a wallet address, or too new for price
  data yet)."
- **Limits:**
  - 5 scans a minute per person (one polite note when exceeded);
  - each coin's answer is reused for 60 s;
  - DexScreener budget for the bot: 10 calls a minute (burst 2), separate from the tracker's 15/min.
  - If the budget is spent, the reply uses the tracker's data and says "live price data busy, try again in a minute".

## 7. The CA guard (every channel except #coin-scan)
- **What it does:** it looks at new and edited messages in other channels. If a message contains a **known coin
  address**, the bot removes it and posts a short notice: "Please post coin addresses in #coin-scan". The notice
  deletes itself after 10 s.
- **Known coin** means the address ends in "pump" or the tracker knows it. Wallet addresses look exactly the same, so
  anything else is left alone: better to miss a few CAs than to delete normal chat.
- **Exempt:** the server owner, the admin / mod roles in config, and every bot (including its own posts).
- **Every removal is logged** (who, which channel, the address) in `bot.out`.
- **Outside the server:** direct messages to the bot are ignored (no scans by DM), and threads count as their parent
  channel.

## 8. When things go wrong
- **The tracker is down or not answering:**
  - no Running-now posts (never stale data);
  - scans fall back to DexScreener only and say "the tracker is offline right now";
  - the guard can still act on "pump" addresses.
- **Discord is down or rate-limiting:** discord.py waits and retries; posts are recorded in `state.db` only once Discord
  accepts them, so nothing is posted twice.
- **DexScreener answers 429 or errors:** wait 60 s; scans fall back as above.
- **Missing permission** (e.g. Manage Messages): log it once an hour and tell the owner in the status line; never crash.
- **Health:** the hourly check (WATCHDOG.md section 3) also checks the bot's pid, the bot.out status freshness and
  bot.err. It restarts the bot only if it is not running. AFTER-RESTART.md gets the start line.

## 9. Testing
- **Pure logic, written test-first with made-up coins and messages:**
  - finding addresses (base58 rules, the 3-per-message cap, no false hits on tx signatures or links);
  - the known-coin rule;
  - the Running-now queue (once per 24 h, 2-minute spacing, 15-minute drop, restart memory);
  - per-user and per-coin rate limits, and the DexScreener budget;
  - post and scan text (labels present; no other-brand names or links);
  - exemptions.
- **Discord events** go through a small fake layer, so the event handlers (new message, edit, delete) are tested
  without Discord.
- **Then one live dry run** in a private test channel the owner can see, before the bot is switched on in the public
  channels.

## 10. Later (separate designs, not built now)
- **Sub-project 2, the website (candled.wtf):** a "Connect Discord" button for signed-in users (Discord sign-in, scope
  `identify`), and a private endpoint the bot calls with a shared secret: "is this Discord user on a paid plan, and
  until when?". The bot then gives and removes the Premium role daily and on demand, logging every change.
- **Sub-project 3, the Candle app:** when someone signs in, the app tells the website which installation it is, so
  the website knows whether that account has paid. Payments are per installation today.
  - Both need Candle accounts switched on first (the owner's Task 9: setting up the Resend email sender).
- **Stage 3 (live alerts):** the callouts for #basic and #premium.
- **The VPS move** (section 3).
