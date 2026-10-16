"""The bot's brain without Discord: the 60-second Running-now round, message decisions, counters and the status line.
app.py only turns these decisions into Discord calls, so everything here is tested with fakes."""
from discord_bot import texts
from discord_bot.handlers import Rules, decide
from discord_bot.limits import PerKeyLimit, TtlCache
from discord_bot.running import RunningQueue
from discord_bot.sources import is_known_coin, scan_info

SCANS_PER_MIN, SCAN_CACHE_S = 5, 60


class Runner:
    def __init__(self, config, state, tracker, dex, test_mode=False):
        self.config, self.state, self.tracker, self.dex, self.test_mode = config, state, tracker, dex, test_mode
        self.queue = RunningQueue(state)
        self.cache = TtlCache(SCAN_CACHE_S)
        self.user_limit = PerKeyLimit(SCANS_PER_MIN, 60)
        self.counts = {"posts": 0, "scans": 0, "removals": 0}
        self.tracker_up = None
        self.last_error = None
        if test_mode and not (config.test_channel and config.test_guard_channel):
            raise ValueError("test mode needs test_channel and test_guard_channel in config.json")
        self.rules = Rules(scan_channel=config.test_channel if test_mode else config.channels["coin_scan"],
                           exempt_roles=set(config.exempt_roles),
                           bot_channels={config.channels["basic"], config.channels["premium"]})

    @property
    def post_channel(self):
        return self.config.test_channel if self.test_mode else self.config.channels["basic"]

    def tick(self, now):
        """One Running-now round: [("post", channel, embed, mint)] -- at most one post (posts are 2 minutes apart)."""
        coins = self.tracker.running()
        self.tracker_up = coins is not None
        if coins:
            self.queue.offer(coins, now)
        if coins is None:
            return []                                   # tracker offline: never post stale data
        c = self.queue.next_due(now)
        return [("post", self.post_channel, texts.running_post(c), c["mint"])] if c else []

    def accepted(self, mint, now):
        self.queue.accepted(mint, now)
        self.counts["posts"] += 1

    def rejected(self, mint, now, error):
        self.queue.rejected(mint, now)
        self.last_error = str(error)[:120]

    def decide_message(self, msg, now):
        if self.test_mode:                              # the dry run touches only the two private test channels
            where = msg.parent_channel or msg.channel
            if where not in (self.config.test_channel, self.config.test_guard_channel):
                return []
        actions = decide(msg, self.rules, scan=lambda a: self._scan(a, now), known=lambda a: is_known_coin(a, self.tracker),
                         user_limit=self.user_limit, now=now)
        self.counts["removals"] += sum(1 for a in actions if a[0] == "delete")
        return actions

    def _scan(self, mint, now):
        self.counts["scans"] += 1
        return scan_info(mint, self.tracker, self.dex, self.cache, now)

    def status_line(self, now):
        up = {None: "unknown", True: "up", False: "offline"}[self.tracker_up]
        return (f"status posts={self.counts['posts']} scans={self.counts['scans']} removals={self.counts['removals']} "
                f"queue={len(self.queue)} tracker={up} test_mode={self.test_mode} last_error={self.last_error}")
