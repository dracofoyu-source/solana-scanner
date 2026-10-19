"""Every tunable number of the tracker, in one place (values from the stage-1 plan / spec)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("TRACKER_DATA") or ROOT / "data" / "v1")
DB_PATH = DATA_DIR / "tracker.db"

# Politeness budgets (shared IP with Candle's bot). pump.fun's edge blocks for 60 s after ~25 fast calls.
PUMP_PER_MIN, PUMP_BURST = 20, 1      # strict 3 s spacing: bursts of 3 drew a 429 on 15 Oct
DEX_PER_MIN, DEX_BURST = 15, 2
# The "Running now" list's on-demand calls (2 per refresh, at most one refresh a minute) get their own allowance on
# top, so they never take the snapshots' calls. 17 Oct: sharing the 15 failed ~40% of refreshes; carving 2 out of the
# 15 made snapshots up to ~1 min late whenever the snapshotter was busy. 3/min refills both calls well within a minute.
DEX_LIST_PER_MIN, DEX_LIST_BURST = 3, 2

WS_URL = "wss://pumpportal.fun/api/data"
DEX_URL = "https://api.dexscreener.com/tokens/v1/solana/"
PUMP_TRADES = "https://swap-api.pump.fun/v2/coins/{mint}/trades"
PUMP_CANDLES = "https://swap-api.pump.fun/v2/coins/{mint}/candles"

SNAPSHOT_AGES_MIN = [1, 2, 3, 5, 10, 15, 30, 60, 120, 240, 480, 1440]
BATCH_WAIT_S = 20                 # a DexScreener batch waits at most this long to fill up to 30 coins
DEAD_AT_MIN, DEAD_H1_TXNS = 60, 5  # at 60 min, < 5 trades in the last hour = dead: no later snapshots

TRADE_AGES_MIN = [10, 60]          # owner 15 Oct: one full grab at 10 min (6% of coins still busy, all 11 runners)
TRADE_DELAY_S = 40                # trade fetch runs after that age's snapshot has had time to land
TRADE_GATE_M5_TXNS = 30           # 15 Oct data: all 11 runners had >= 35 trades/5 min at age 3 min
TRADE_MAX_PAGES = 40              # 100 trades a page, newest first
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
MOMENTS_MIN = [2, 5, 10, 15, 30, 60]
RUNNER_MULT = 10
HORIZON_H = 24

FLUSH_S = 20
MIN_FREE_GB = 5
AUDIT_EVERY_DAYS, AUDIT_N = 7, 200
PRIO = {"grade1m": 0, "grade5m": 0, "trades": 1, "audit": 3}   # grading must never starve behind trades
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

API_PORT = 8790                   # read-only local service for the browser extension (127.0.0.1 only)
API_RETRY_S = 60                  # if the port is taken, try again this often (the tracker keeps recording)
