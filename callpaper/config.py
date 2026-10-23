"""The locked numbers of RULES.md (owner, 23 Oct 2026). Changing one is a new test, not a tweak."""
LIVE_CHANNEL = "1560778973020160010"          # the bot's live callout channel (state.db tracked.channel)
STATE_DB = "data/discord/state.db"            # the Discord bot's memory, read only
HOME = "data/callpaper"                       # paper.db + status.json

JUP_QUOTE = "https://lite-api.jup.ag/swap/v1/quote"
SOL_MINT = "So11111111111111111111111111111111111111112"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
LAMPORTS = 1_000_000_000

TRADE_USD = 10.0                              # per callout, at the SOL price when the program first starts
START_USD = 1000.0                            # each rule's pretend book
FEE_LAMPORTS = 200_000                        # 0.0002 SOL network + priority fee per transaction (practice-trader's)

BUY_DELAY_S = 5                               # the buy quote is taken at least this long after the post
BUY_DEADLINE_S = 60                           # ... and never later than this: "missed"
RETRY_S = 5                                   # a failed buy or fill quote is retried this often
CHECK_EVERY_S = 60                            # each open trade's sell quote, at most this often
FILL_DELAY_S = 3                              # a triggered sale fills at a fresh quote at least this much later
NO_ROUTE_S = 1800                             # Jupiter answering "can't sell" this long: closed at 0 (RULES 7.1)
QUOTES_PER_MIN = 16                           # owner, 23 Oct: Jupiter's free ~5 per ~11 s is shared on the server
QUOTES_PER_10S = 3
POLL_S = 2                                    # how often the bot's posts are read

STOP_R = 0.70                                 # A and B: stop at -30%
ARM_R = 1.5                                   # A: the trail starts once the best check was +50%
TRAIL = 0.70                                  # A: ... and sells 30% under that best
A_MAX_S = 4 * 3600
B_TAKE_R = 1.5                                # B: take +50%
B_MAX_S = 3600
C_MAX_S = 300

LINE = 0.90                                   # A: FAILED below 90% of the start
JUDGE_AFTER = 300                             # A: judged when its 300th trade closes
RULES = ("A", "B", "C")
