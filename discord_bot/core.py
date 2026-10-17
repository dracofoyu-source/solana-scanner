"""The bot's brain without Discord: the 60-second Running-now round, message decisions, counters and the status line.
app.py only turns these decisions into Discord calls, so everything here is tested with fakes.

Channels are known by id once app.py has found them by name at start (configure()), so renaming a channel later
can't confuse the guard; until then -- or if #coin-scan can't be found -- the bot neither scans nor removes anything."""
from discord_bot import texts
from discord_bot.handlers import Rules, decide, honeypot_hit
from discord_bot.limits import PerKeyLimit, TtlCache
from discord_bot.running import RunningQueue
from discord_bot.sources import is_known_coin, scan_info
from tracker.api import RUN_MIN_MC, RUN_MIN_RISE_PCT, RUN_MIN_VOL_H1

SCANS_PER_MIN, SCAN_CACHE_S = 5, 60


def safe_str(e, limit=120):
    """Text of an error that can't itself fail (some network errors raise inside their own str())."""
    try:
        return f"{type(e).__name__}: {e}"[:limit]
    except Exception:
        return type(e).__name__


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


class Runner:
    def __init__(self, config, state, tracker, dex, test_mode=False):
        if test_mode and not (config.test_channel and config.test_guard_channel):
            raise ValueError("test mode needs test_channel and test_guard_channel in discord_bot/config.json")
        self.config, self.state, self.tracker, self.dex, self.test_mode = config, state, tracker, dex, test_mode
        self.queue = RunningQueue(state)
        self.cache = TtlCache(SCAN_CACHE_S)
        self.user_limit = PerKeyLimit(SCANS_PER_MIN, 60)
        self.note_limit = PerKeyLimit(1, 60)
        self.counts = {"posts": 0, "scans": 0, "removals": 0, "verified": 0, "unverified": 0, "kicks": 0}
        self.tracker_up = None
        self.last_error = None
        self.ids, self.rules = {}, None
        self.gate_on = False                            # set by app.py once the ✅ gate's message and role are found

    def configure(self, ids, notice=None):
        """ids: {"basic", "premium", "coin_scan", "test", "test_guard"} -> channel id (str) or None if not found."""
        self.ids = dict(ids)
        scan = self.ids.get("test") if self.test_mode else self.ids.get("coin_scan")
        guard_ok = bool(scan) and (not self.test_mode or bool(self.ids.get("test_guard")))
        self.rules = Rules(scan_channel=scan, exempt_roles=set(self.config.exempt_roles),
                           bot_channels={self.ids.get("basic"), self.ids.get("premium")} - {None},
                           notice=notice or texts.NOTICE_USE_SCAN) if guard_ok else None
        return guard_ok

    @property
    def post_channel(self):
        return self.ids.get("test") if self.test_mode else self.ids.get("basic")

    def tick(self, now):
        """One Running-now round: [("post", channel_id, embed, mint)] -- at most one post (posts are 2 minutes apart).
        The tracker's list says which coins to consider; each coin's numbers are re-checked live right before it is
        posted, and a coin that no longer qualifies is dropped (never post stale numbers)."""
        coins = self.tracker.running()
        self.tracker_up = coins is not None
        if coins is None or not self.post_channel:
            return []
        self.queue.offer(coins, now)
        c = self.queue.next_due(now)
        if c is None:
            return []
        fresh, status = self.dex.lookup(c["mint"])
        if status in ("busy", "error"):
            return []                                   # no live numbers right now: try again next round
        if fresh is None:
            self.queue.drop(c["mint"])
            return []
        chg = _f((fresh.get("chg") or {}).get("h1"))
        mc = _f(fresh.get("mc")) or _f(fresh.get("fdv"))
        vol = _f((fresh.get("vol") or {}).get("h1"))
        if chg is None or chg < RUN_MIN_RISE_PCT or (mc or 0) < RUN_MIN_MC or (vol or 0) < RUN_MIN_VOL_H1:
            self.queue.drop(c["mint"])                  # no longer running: not posted (it may come back later)
            return []
        pc = _f(fresh.get("pc"))
        coin = {"mint": c["mint"], "name": fresh.get("name") or c.get("name"),
                "symbol": fresh.get("symbol") or c.get("symbol"), "mc": mc, "change_h1": chg,
                "change_m5": _f((fresh.get("chg") or {}).get("m5")), "vol_h1": vol,
                "age_min": (now - pc / 1000) / 60 if pc else c.get("age_min"),
                "graduated": bool(c.get("graduated")) or fresh.get("dex") not in (None, "pumpfun")}
        return [("post", self.post_channel, texts.running_post(coin), c["mint"])]

    def accepted(self, mint, now):
        self.queue.accepted(mint, now)
        self.counts["posts"] += 1

    def rejected(self, mint, now, error):
        self.queue.rejected(mint, now)
        self.last_error = safe_str(error)

    def decide_message(self, msg, now):
        if self.rules is None:
            return []                                   # #coin-scan not found at start: scanning and the guard are off
        if self.test_mode:                              # the dry run touches only the two private test channels
            where = msg.parent_channel or msg.channel
            if where not in (self.ids.get("test"), self.ids.get("test_guard")):
                return []
        return decide(msg, self.rules, scan=lambda a: self._scan(a, now),
                      known=lambda a: is_known_coin(a, self.tracker), user_limit=self.user_limit, now=now,
                      note_limit=self.note_limit)

    def removed(self):
        self.counts["removals"] += 1

    def role_changed(self, given):
        self.counts["verified" if given else "unverified"] += 1

    def honeypot_hit(self, msg):
        """Works in the real honeypot also during the dry run (owner, 16 Oct), like the ✅ gate."""
        return honeypot_hit(msg, self.ids.get("honeypot"), self.config.exempt_roles)

    def kicked(self):
        self.counts["kicks"] += 1

    def _scan(self, mint, now):
        self.counts["scans"] += 1
        return scan_info(mint, self.tracker, self.dex, self.cache, now)

    def status_line(self, now):
        up = {None: "unknown", True: "up", False: "offline"}[self.tracker_up]
        return (f"status posts={self.counts['posts']} scans={self.counts['scans']} removals={self.counts['removals']} "
                f"queue={len(self.queue)} tracker={up} guard={'on' if self.rules else 'OFF'} "
                f"gate={'on' if self.gate_on else 'OFF'} verified={self.counts['verified']} "
                f"unverified={self.counts['unverified']} kicks={self.counts['kicks']} test_mode={self.test_mode} "
                f"last_error={self.last_error}")
