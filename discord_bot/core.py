"""The bot's brain without Discord: the 60-second Running-now round, message decisions, counters and the status line.
app.py only turns these decisions into Discord calls, so everything here is tested with fakes.

Channels are known by id once app.py has found them by name at start (configure()), so renaming a channel later
can't confuse the guard; until then -- or if #coin-scan can't be found -- the bot neither scans nor removes anything."""
import json

from discord_bot import cards, texts, tracking, tuner
from discord_bot.handlers import Rules, decide, honeypot_hit
from discord_bot.limits import PerKeyLimit, TtlCache
from discord_bot.running import RunningQueue
from discord_bot.score import UNBACKED_VOL_MC, unbacked  # noqa: F401 (UNBACKED_VOL_MC: the cut, for readers)
from discord_bot.sources import is_known_coin, scan_info
from tracker.api import RUN_MIN_MC, RUN_MIN_RISE_PCT, RUN_MIN_VOL_H1

SCANS_PER_MIN, SCAN_CACHE_S = 5, 60
# Callouts are pickier than the extension's Running-now list (owner, 18 Oct: "it's giving coins which have already
# surged then dropped"). Of 385 past posts with full price data, those under $25K went -50% before +50% about half the
# time; from $25K it was about 1 in 3, in both halves of the record. Not posted while the price is falling hard right now.
# Since the self-tuner (owner, 23 Oct: "Self-tune, with limits") this is the default: data/discord/tuned.json may move it
# within $20K-$40K (tuner.py), read every round.
# Owner, 26 Oct: "I want more coins" -- $20K (research/callouts/more_coins/REPORT.md: measured fairly, the whole
# $20K+ set dumped first about as often as the $25K+ set, +1.3 points, and ~39 new coins a day).
CALL_MIN_MC = 20_000
CALL_MIN_CHG_M5 = -10
# Launch bundles (owner, 19 Oct: "some coins have VERY high bundle rate"). The 19 Oct evidence for skipping them was
# mostly a market-cap artifact (research/callouts/RESULTS.md, 20 Oct): measured fairly, >= 50%-bundled calls go +50%
# before -50% MORE often, yet drop 50% within an hour and die by 24 h more often too (verify/VERIFY.md). Owner, 20 Oct:
# "Warn only" -- they are posted with a red line on the card. BUNDLE_SKIP = True leaves them out again.
BUNDLE_SKIP_PCT = 50
BUNDLE_SKIP = False
BUNDLE_TRIES = 3                 # rounds a coin waits for an unmeasurable launch before it is posted with "couldn't check"
BUNDLE_BUSY_ROUNDS = 6           # same when the bundle budget stays busy (a 5-page launch needs 5; pump.fun throttling)
# Crowded coins (research/callouts round 1, 20 Oct): calls on coins that already had >= 145 holders dumped first (-50%
# before +50%) more often -- held out on the newest 289 posts at $25K+, the rest dumped 34% vs 43% overall, at a cost of
# 45 of 120 2x runners. The bot's holder count comes from the safety report, which the research couldn't see in the past,
# so for now this only logs "would skip" (CROWD_SKIP = False) to check the cut against live counts first.
CROWD_HOLDERS = 145
CROWD_SKIP = False
# Unbacked launch-curve prices (owner OK, 21 Oct): a "pumpfun"-curve coin whose 1 h volume is under 20% of its market cap
# (score.UNBACKED_VOL_MC) is left out like a bundle skip -- 47 past posts were like this, 72% never moved +-50% in 24 h,
# and they were 9 of the first 12 "Strong" posts (research/callouts/BACKLOG.md).
UNBACKED_SKIP = True
# Result tracking edits the posts themselves (owner, 23 Oct): Discord lets a bot edit ~5 messages per 5 s in a channel,
# so a round sends at most this many; the rest go out at their next 5-minute check.
EDITS_PER_ROUND = 20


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
    def __init__(self, config, state, tracker, dex, test_mode=False, safety=None, trackerdb=None, prices=None,
                 bundles=None, tuned_path=None):
        if test_mode and not (config.test_channel and config.test_guard_channel):
            raise ValueError("test mode needs test_channel and test_guard_channel in discord_bot/config.json")
        self.config, self.state, self.tracker, self.dex, self.test_mode = config, state, tracker, dex, test_mode
        self.safety, self.trackerdb, self.prices = safety, trackerdb, prices     # None in tests that don't need them
        self.bundles = bundles                          # launch-bundle client; None: no bundle check or card line
        self.tuned_path = tuned_path                    # the self-tuner's settings file; None: the built-in values
        self.tuned = dict(tuner.DEFAULTS, min_mc=float(CALL_MIN_MC))
        self.bundle_tries = {}                          # mint -> rounds its launch couldn't be measured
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
        """One Running-now round: [("post", channel_id, embed, mint, meta)] -- at most one post (2 minutes apart) --
        or [("skip", None, None, mint, {"log": line})] for a coin left out for heavy launch bundles.
        The tracker's list says which coins to consider; each coin's numbers are re-checked live right before it is
        posted, and a coin that no longer qualifies is dropped (never post stale numbers)."""
        if self.tuned_path is not None:
            self.tuned = tuner.load(self.tuned_path)    # never raises: a bad file means the defaults
        floor = self.tuned["min_mc"]
        coins = self.tracker.running()
        self.tracker_up = coins is not None
        if coins is None or not self.post_channel:
            return []
        self.queue.offer([c for c in coins if (_f(c.get("mc")) or 0) >= floor], now)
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
        m5 = _f((fresh.get("chg") or {}).get("m5"))
        if chg is None or chg < RUN_MIN_RISE_PCT or (mc or 0) < max(RUN_MIN_MC, floor) \
                or (vol or 0) < RUN_MIN_VOL_H1 or (m5 is not None and m5 <= CALL_MIN_CHG_M5):
            self.queue.drop(c["mint"])                  # no longer running: not posted (it may come back later)
            return []
        thin = unbacked(fresh)
        if UNBACKED_SKIP and thin:
            self.queue.drop(c["mint"])
            line = (f"skipped {c['mint']}: price not backed by trading (1h vol {texts.money(thin[0])} vs MC "
                    f"{texts.money(thin[1])})")
            try:
                self.state.skip_bundled(c["mint"], now)   # the same "left out for a day" memory as bundles; not a post
            except Exception:
                line += " (state.db write failed)"
            return [("skip", None, None, c["mint"], {"log": line})]
        bundle, b_status = None, None
        queued = {x["mint"] for _, x in self.queue.q}
        self.bundle_tries = {m: n for m, n in self.bundle_tries.items() if m in queued}   # gone coins: forgotten
        if self.bundles is not None:
            bundle, b_status = self.bundles.lookup(c["mint"], now)
            if b_status != "ok":
                busy, err = self.bundle_tries.get(c["mint"], (0, 0))
                busy, err = (busy + 1, err) if b_status == "busy" else (busy, err + 1)
                self.bundle_tries[c["mint"]] = (busy, err)
                if busy < BUNDLE_BUSY_ROUNDS and err < BUNDLE_TRIES:
                    return []                           # no budget / a long launch still being read / an error: retry
                # still unmeasurable after 3 rounds: post with "couldn't check" -- a broken source never stops the calls
            elif BUNDLE_SKIP and (_f(bundle.get("supply_pct")) or 0) >= BUNDLE_SKIP_PCT:
                self.queue.drop(c["mint"])
                line = f"skipped {c['mint']}: launch bundles {bundle['supply_pct']:.0f}% of supply"
                try:
                    self.state.skip_bundled(c["mint"], now)   # not offered again for a day; not a post, not in /stats
                except Exception:                    # still skipped (its bundles stay cached), just maybe offered again
                    line += " (state.db write failed)"
                self.bundle_tries.pop(c["mint"], None)
                return [("skip", None, None, c["mint"], {"log": line})]
        self.bundle_tries.pop(c["mint"], None)
        d = dict(fresh, name=fresh.get("name") or c.get("name"), symbol=fresh.get("symbol") or c.get("symbol"))
        safety, status = self.safety.lookup(c["mint"], now) if self.safety else (None, "error")
        holders = (safety or {}).get("holders")
        known = isinstance(holders, int) and not isinstance(holders, bool)
        # every post: the safety report's holder count, to set the crowd cut on live data (owner OK, 21 Oct)
        out = [("watch", None, None, c["mint"],
                {"log": f"holders {c['mint']}: {holders if known else 'n/a'} (rugcheck)"})]
        if known and holders >= CROWD_HOLDERS:
            line = f"{c['mint']}: crowded ({holders:,} holders)"
            if CROWD_SKIP:
                self.queue.drop(c["mint"])
                try:
                    self.state.skip_bundled(c["mint"], now)   # the same "left out for a day" memory as bundles
                except Exception:
                    line += " (state.db write failed)"
                return [("skip", None, None, c["mint"], {"log": "skipped " + line})]
            out.append(("watch", None, None, c["mint"], {"log": "would skip " + line}))   # watch only: still posted
        facts = self.trackerdb.facts(c["mint"], now) if self.trackerdb else None
        embed, meta = cards.build("post", c["mint"], d, safety, status, facts, now, bundle=bundle,
                                  bundle_status=b_status, tuned=self.tuned)
        return [("post", self.post_channel, embed, c["mint"], meta)] + out   # the post first, then its log lines

    def accepted(self, mint, now, channel=None, message_id=None, meta=None):
        """Discord took the post: count it, and follow it for 24 h if it has a reference price."""
        self.queue.accepted(mint, now)
        self.counts["posts"] += 1
        if message_id and meta and meta.get("ref_px"):
            self.state.add_tracked(str(message_id), mint, str(channel), now, meta["ref_px"], meta.get("ref_mc"),
                                   meta.get("score"), meta.get("band"))
            if meta.get("vol_mc") is not None:      # what the self-tuner judges the Good / Weak cut points on
                try:
                    self.state.put(f"volmc:{message_id}", repr(round(meta["vol_mc"], 6)))
                except Exception:
                    pass                            # tracking still works; the tuner falls back to a snapshot
            if meta.get("guess"):                   # the guess line shown and its inputs, to score it against "best"
                try:
                    self.state.put(f"guess:{message_id}", json.dumps(meta["guess"], separators=(",", ":")))
                except Exception:
                    pass

    def record(self):
        """/stats rows: only the posts in the channel the bot posts in now (dry-run posts stay out of the live record)."""
        return [r for r in self.state.all_tracked() if r["channel"] == str(self.post_channel)]

    def track(self, now):
        """Each round (every minute): price-check the posts not checked for 5 minutes (1 minute in a post's first 30,
        tracking.due), least recently checked first, as far as the budget goes (6 batched calls a minute = 180 coins)
        -> [(channel, message_id, MC line)] edits of the posts. At most EDITS_PER_ROUND: a post past it isn't marked
        shown, so its line goes out at its next check (the 24 h result always goes out: it is the last one)."""
        if self.prices is None:
            return []
        rows = [r for r in self.state.active_tracked() if tracking.due(r, now)]
        out = []
        for i in range(0, len(rows), 30):
            chunk = rows[i:i + 30]
            mints = [r["mint"] for r in chunk]
            # graduated coins: never priced from DexScreener's frozen launch-curve pair (sources.PriceClient)
            px = self.prices.prices(mints, graduated=self.trackerdb.graduated(mints) if self.trackerdb else set())
            if px is None:
                break
            for r in chunk:
                updates, line = tracking.check(r, px.get(r["mint"]), now, quick=tracking.quick(r, now))
                if line and len(out) >= EDITS_PER_ROUND and not updates.get("done"):
                    updates.pop("shown", None)
                    line = None
                self.state.update_tracked(r["message_id"], **updates)
                if line:
                    out.append((r["channel"], r["message_id"], line))
        return out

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
        return scan_info(mint, self.tracker, self.dex, self.cache, now, safety=self.safety, trackerdb=self.trackerdb,
                         bundles=self.bundles, tuned=self.tuned)

    def status_line(self, now):
        up = {None: "unknown", True: "up", False: "offline"}[self.tracker_up]
        return (f"status posts={self.counts['posts']} scans={self.counts['scans']} removals={self.counts['removals']} "
                f"queue={len(self.queue)} tracker={up} guard={'on' if self.rules else 'OFF'} "
                f"tracking={len(self.state.active_tracked())} "
                f"gate={'on' if self.gate_on else 'OFF'} verified={self.counts['verified']} "
                f"unverified={self.counts['unverified']} kicks={self.counts['kicks']} test_mode={self.test_mode} "
                f"last_error={self.last_error}")
