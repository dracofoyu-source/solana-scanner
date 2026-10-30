"""Every tunable number of the tracker, in one place (values from the stage-1 plan / spec)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("TRACKER_DATA") or ROOT / "data" / "v1")
DB_PATH = DATA_DIR / "tracker.db"

# Politeness budgets (shared IP with Candle's bot). pump.fun's edge blocks for 60 s after ~25 fast calls.
PUMP_PER_MIN, PUMP_BURST = 20, 1      # strict 3 s spacing: bursts of 3 drew a 429 on 15 Oct
# 30 Oct, pump.fun's website API: its candles share a small per-IP budget (7 fast calls drew a 429 "retry-after 4",
# while x-ratelimit-remaining still said 599) but its trade list doesn't (30 calls back to back: all 200). So the
# trade list gets its own lane and worker: candle 429s and slow grades can't hold up the live 10/60-minute trade
# downloads. PUMP_PER_MIN above stays live_context's timing bound (and its tests); the candles have their own budget:
PUMP_TRADES_PER_MIN, PUMP_TRADES_BURST = 60, 2
# 30 Oct 12:04-12:44 UTC, live: /candles at 3 s spacing (20 a minute) answered 429 "Retry-After 4" to 45-47% of the
# calls, about every other call, so it wants them ~7 s apart. 8 a minute = 7.5 s. (Burst stays PUMP_BURST = 1.)
PUMP_CANDLE_PER_MIN = 8
DEX_PER_MIN, DEX_BURST = 15, 2
# The "Running now" list's on-demand calls (2 per refresh, at most one refresh a minute) get their own allowance on
# top, so they never take the snapshots' calls. 17 Oct: sharing the 15 failed ~40% of refreshes; carving 2 out of the
# 15 made snapshots up to ~1 min late whenever the snapshotter was busy. 3/min refills both calls well within a minute.
DEX_LIST_PER_MIN, DEX_LIST_BURST = 3, 2

WS_URL = "wss://pumpportal.fun/api/data"
DEX_URL = "https://api.dexscreener.com/tokens/v1/solana/"
# pump.fun's website API (owner 29 Oct). The old swap-api.pump.fun/v2 trades + candles answer 410 "deprecated" since
# 28 Oct 2026 03:06 EDT; these are what pump.fun's own site reads now (research/pumpfun-410: 5,530/5,530 saved trades
# and 42/42 runner labels the same). No key; x-ratelimit-limit 600 a minute per IP.
PUMP_CHAIN = "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"
PUMP_TRADES = "https://frontend-api-v3.pump.fun/trades/" + PUMP_CHAIN + "/{mint}"
PUMP_CANDLES = "https://frontend-api-v3.pump.fun/candles/" + PUMP_CHAIN + "/{mint}"
SOL_QUOTES = ("11111111111111111111111111111111",              # SOL on the bonding curve
              "So11111111111111111111111111111111111111112")    # wrapped SOL on PumpSwap
# Wallets the old trade list gave as a different address in every coin (their per-coin token account) and the new
# one gives as the real wallet: saved as "<wallet>:<mint>", so the lab's wallet clues stay as they were learned.
# Seen 29 Oct: a PumpSwap bot (the transaction signer), new in v3, 21 of a graduated coin's first 100 PumpSwap trades.
PUMP_PER_COIN_WALLETS = ("HTVZVEQMBsNanubDPTs3CxDAEGNFQHJY8c1441iy2S5r",)
CANDLE_COUNT = 300                # bars per call (the API answers 400 above 300; the old one gave 1,000)
CANDLE_MAX_PAGES = {"1m": 5, "5m": 3}   # launch..15 h <= 901 one-minute bars (4 pages); ..25.5 h <= 307 five-minute (2)

SNAPSHOT_AGES_MIN = [1, 2, 3, 5, 10, 15, 30, 60, 120, 240, 480, 1440]
BATCH_WAIT_S = 20                 # a DexScreener batch waits at most this long to fill up to 30 coins
DEAD_AT_MIN, DEAD_H1_TXNS = 60, 5  # at 60 min, < 5 trades in the last hour = dead: no later snapshots

TRADE_AGES_MIN = [10, 60]          # owner 15 Oct: one full grab at 10 min (6% of coins still busy, all 11 runners)
TRADE_DELAY_S = 40                # trade fetch runs after that age's snapshot has had time to land
TRADE_GATE_M5_TXNS = 30           # 15 Oct data: all 11 runners had >= 35 trades/5 min at age 3 min
TRADE_MAX_PAGES = 40              # 100 trades a page, newest first (the 60-minute top-up)
# Owner 20 Oct: the 10-minute download may go deeper: at 40 pages, ~43 of the busiest coins a day (~4.5% of runners)
# stopped short of their launch and got no trade clues in the lab. 80 (8,000 trades, ~4 min at 3 s a page) still lands
# inside the live 10-minute window (scanner.LIVE_MAX_LATE_S[10] = 300 s) when the job starts on time; 100 never could.
TRADE_MAX_PAGES_FIRST = 80
TRADE_DEADLINE_S = {10: 900, 60: 1800}
EARLY_FAKE_SAMPLE_PCT = 10        # also grab 1 in 10 coins that were busy earlier but are quiet at 10 min
TRADE_RETRY_S = 60                # a failed grab is retried a minute later (its deadline still applies)
# Budget (owner 15 Oct, replay of 6,960 coins): copycat instant coins skipped, 1-in-10 sample, 60-min top-up only
# for coins still busy -> ~19.7 pump.fun calls/min incl. grading; under load the 60-min top-ups drop first.

INSTANT_SOL = 80                  # creator bought (almost) the whole 85-SOL curve in the launch transaction
INSTANT_MIGRATE_S = 5

GRADE1M_AGE_H, GRADE1M_DEADLINE_H = 15, 16.5   # the API only returns the latest 1,000 one-minute candles
GRADE5M_AGE_H = 25.5             # 24 h after the latest (60-min) alert + margin
GRADE_RETRY_S = 1200             # a failed 24 h candle fetch is retried 20 min later...
GRADE_GIVE_UP_H = 80             # ...until here (5-min candles reach back ~83 h)
# ...except when it failed only for a passing reason (429s, a timeout / lost connection, a 5xx): then it keeps being
# retried until this many hours after launch (the website API keeps days of history; 30 Oct backlog after the 410
# outage). Grader only: GRADE_GIVE_UP_H stays what the lab's clues and labels read (it is in lab.CLUE_CONSTANTS).
GRADE_RETRY_CAP_H = 168
MOMENTS_MIN = [2, 5, 10, 15, 30, 60]
RUNNER_MULT = 10
RUNNER_WICK_MAX = 3               # a candle's top counts at most 3x its own open/close (owner, 20 Oct: 10x must be held)
PRICE_LISTS_MAX_DIFF = 2          # 5-min vs 1-min candles of the same minutes further apart than this: unknown history
# Non-standard curves (owner chose to fix it, 22 Oct): a standard pump.fun curve starts at 30 virtual SOL x 1.073e9
# virtual tokens and can't trade below that launch price before graduation (tokens only come out of the curve), nor
# below ~0.6x it after (PumpSwap pool of ~85 SOL + ~206M tokens). Seen 15-20 Oct: ~17% of graded coins close far lower;
# their "10x" starts at a median 0.02x launch on a pool of ~1 SOL, not a run (see grader.nonstandard_curve).
LAUNCH_PRICE = 30 / 1.073e9       # SOL per token on a standard curve at launch (27.96 SOL market cap at 1e9 supply)
NONSTD_PRE_X = 0.9                # before graduation: a close below 0.9x launch can't happen on a standard curve
NONSTD_ANY_X = 0.5                # under the post-graduation floor (~0.6x launch): can't happen at any time
NONSTD_MIN_CANDLES = 2            # two separate closes, so one stray print can't decide (as the held 10x needs two)
NONSTD_GRAD_X = 12                # a standard curve graduates at ~14.7x launch: from the first candle that opens or
                                  # closes at 12x it may have graduated (coins.migrated is missing or late for some)
NONSTD_GRAD_HIGH_X = 14           # ... or that trades at 14x at all: snipers often sell in the graduation candle itself,
                                  # so it can open and close lower (seen: 73 of 883 normal graduations)
HORIZON_H = 24

FLUSH_S = 20
MIN_FREE_GB = 5
AUDIT_EVERY_DAYS, AUDIT_N = 7, 200
PRIO = {"grade1m": 0, "grade5m": 0, "trades": 1, "grade_late": 2, "audit": 3}   # grading must never starve behind trades
# ...except a 24 h grade already this many hours overdue (a backlog after an outage, like 28-29 Oct): it waits behind the
# live 10/60-minute trade downloads, whose 15/30-minute deadlines would otherwise expire into new holes
GRADE_LATE_H = 2
# GMGN's X tracker (owner 17 Oct: "integrate X calls into the coin tracker"): tweets that mention a coin, from GMGN's
# own public feed (no sign-in; it refuses Python's default identity, so it gets a browser one, like Candle's holder
# map).
# 1-hour test 17 Oct: ~5 coin tweets/min, 0 missed pages at one call per 15 s, tweets seen ~8 s after posting, ~8
# brand-new pump.fun coins/hour tweeted while <= 10 min old. Recorded only ("xcalls" day files); clues after 24 Oct.
XFEED_URL = "https://gmgn.ai/vas/api/v1/twitter/messages"
XFEED_EVERY_S = 15
XFEED_BACKOFF_S = 120             # after a refusal (403/429): wait this long before asking again
XFEED_RETRY_S = 30                # after any other error (timeout, network, odd answer)
XFEED_USER_TAGS = ("kol", "trader", "master", "politics", "media", "companies", "founder", "exchange", "celebrity",
                   "binance_square", "instagram", "exchange_listing", "other")
XFEED_TW_TYPES = ("tweet", "quote", "reply", "repost", "pin", "photo", "name", "handle", "description", "banner")
# Two more GMGN public lists (owner 17 Oct: record both so later lab rounds can test them as clues). Recorded only.
# Smart-money trades ("smartbuys" day files). Measured 18 Oct: a page of 100 covers ~1.5-2 min (~50-85 trades/min),
# so one call per 15 s keeps a wide margin. It refuses a request without GMGN's Referer (xfeed's identity has it).
SMART_URL = "https://gmgn.ai/api/v1/smartmoney_cards/trades/sol"
SMART_EVERY_S = 15
SMART_BACKOFF_S = 120             # after a refusal (403/429)
SMART_RETRY_S = 30                # after any other error
# Telegram calls ("tgcalls" day files). Measured 18 Oct: a page (asks 30, gets 20) covers ~16 min (~1 call/min), so
# half of that is far above the 60 s cap: one call a minute.
TG_URL = "https://gmgn.ai/vas/api/v1/tg/messages"
TG_EVERY_S = 60
TG_BACKOFF_S = 120                # after a refusal (403/429)
TG_RETRY_S = 60                   # after any other error (never sooner than the normal pace)

# Helius live trade-feed TEST (research/live-trade-feed.md; owner 16 Oct: free plan side-by-side test first). A separate
# process the owner starts (python -m tracker.tradefeed run --hours H); the tracker itself never starts or reads it.
HELIUS_TEST_ON = False            # OFF: `run` refuses until this is True (it spends the owner's Helius credits)
HELIUS_KEY_FILE = ROOT / "secrets" / "helius_key.txt"     # the owner's key (git-ignored); read at run time only
HELIUS_WS = "wss://mainnet.helius-rpc.com/?api-key={key}"
HELIUS_RPC = "https://mainnet.helius-rpc.com/?api-key={key}"
HELIUS_DIR = DATA_DIR.parent / "helius-test"              # its own folder, never the tracker's day files
HELIUS_WATCH_S = 600              # each coin is streamed for its first 10 minutes, then unsubscribed
HELIUS_JOIN_MAX_S = 60            # a coin older than this when first seen is skipped (its start is already gone)
HELIUS_POLL_S = 1.5               # how often tracker.db is read (read-only) for new coins
HELIUS_SKIP_INSTANT = True        # copycat instant coins graduate at launch: the tracker never downloads their trades
HELIUS_MAX_CONNECTIONS = 1        # free plan allows 5; the test stays at 1
HELIUS_MAX_SUBS = 1000            # subscriptions per connection (the plan's limit); ~150 are open at a time
HELIUS_REQ_PER_S = 5              # subscribe / unsubscribe requests per second at most (free plan: 10 calls/s)
HELIUS_PING_S = 60                # Helius drops a connection after 10 idle minutes; no pong by the next ping = dead
HELIUS_BACKOFF_S = (2, 120)       # reconnect wait: doubles from 2 s up to 120 s
HELIUS_CREDITS_PER_MB = 20        # streaming: 2 credits per 0.1 MB of uncompressed messages (MB = 1,000,000 bytes)
HELIUS_CREDITS_PER_CALL = 1       # one plain RPC call (getHealth)
HELIUS_CREDIT_BUDGET = 800_000    # stops when this month's estimate reaches this (free plan: 1,000,000 a month)
HELIUS_MAX_HOURS = 96
HELIUS_EDGE_S = 5                 # compare: trades this close to a window's start or end aren't judged

# Helius miss check (owner 20 Oct: "Buy Helius for this", then "Prove it on free first"): tracker/misscheck.py grades
# the coins the tracker never grades (grader.is_candidate False) from their own trades, to count the 10x runners the
# candidate rule never looks at. Its own process (server service candle-misscheck); it only ever reads tracker.db.
# 20 Oct probe: Helius matched 149/149 of a busy coin's first-10-minute trades and a 3,922-trade runner's grade at all
# 6 moments; a never-graded coin costs ~12 credits (~22 if the empty last page is billed: see STOP_ON_SHORT_PAGE).
MISS_ON = True
MISS_SHARE = 0.06                 # share of never-graded coins checked: ~1,500 a day of ~24,600; 1.0 = every coin
MISS_FROM = 1792195200            # 17 Oct 2026 00:00 UTC: coins created before this aren't checked
MISS_MIN_AGE_H = 25.5             # like the tracker's 24 h grade: 24 h after the latest (60-min) alert + margin
MISS_CREDIT_BUDGET = 700_000      # Helius credits a month (UTC) for this check; the free plan has 1,000,000 for
                                  # everything (the trade-feed test's own 800,000 cap is separate: never run both).
                                  # Owner 22 Oct: "Stay free, raise limit" (was 300,000; ~1,400 coins/day x ~15 = ~650k)
MISS_MAX_PAGES = 20               # 20,000 transactions (~2,000 credits): a busier coin is noted "too busy", not graded
MISS_STOP_ON_SHORT_PAGE = True    # Helius sends an empty last page after a short one; skipping it saves ~10 credits a
                                  # coin. 22 Oct: 7,243 of 7,243 free-plan coins ended so, 0 short pages followed by more;
                                  # owner: "Yes, skip it". While True a later page can't be seen: set False for a
                                  # while to re-check (the report's "short pages followed by more" counts them then)
MISS_GAP_S = 1.0                  # at least this long between two Helius calls (free plan: 10 a second)
MISS_POLL_S = 300                 # nothing to do: look for newly old-enough coins this often
MISS_DB = DATA_DIR / "misscheck.db"

API_PORT = 8790                   # read-only local service for the browser extension (127.0.0.1 only)
API_RETRY_S = 60                  # if the port is taken, try again this often (the tracker keeps recording)
