"""Result tracking and /stats (discord_bot/tracking.py, state.py's tracked table, sources.PriceClient, Runner.track):
milestones once each, the -50% drop, the 24 h result, honest stats over every post."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import pathlib
import tempfile
from tests._t import run
from discord_bot import texts, tracking
from discord_bot.sources import PriceClient
from discord_bot.state import State

T = 1_800_000_000.0
DAY = 86400


def row(**kw):
    r = {"message_id": "m1", "mint": "MINT1", "channel": "50", "posted": T, "ref_px": 1.0, "ref_mc": 10000.0,
         "score": 80, "band": "STRONG", "hit": "", "best": None, "last": None, "final": None, "done": 0, "checked": 0}
    r.update(kw)
    return r


def apply(r, px, now):
    updates, line = tracking.check(r, px, now)
    r.update(updates)
    return line


def test_mc_change_goes_on_the_post_not_in_replies():
    """Owner, 23 Oct: "instead of it spamming and showing down 50% make it show the mc change beside the original
    post" -- one line on the post, edited when the MC moved 10% since it was last shown or at a milestone / -50%."""
    r = row()
    assert apply(r, 1.5, T + 300) == "MC $10.0K → $15.0K (+50%)"                 # first check: always shown
    assert apply(r, 1.55, T + 600) is None and r["shown"] == 1.5                 # moved 3%: no edit
    assert apply(r, 2.1, T + 900) == "MC $10.0K → $21.0K (+110%, best 2.1x)" and r["hit"] == "2"
    assert apply(r, 6.0, T + 1200) == "MC $10.0K → $60.0K (+500%, best 6.0x)"   # past 3x and 5x: one edit
    assert set(r["hit"].split(",")) == {"2", "3", "5"}
    assert apply(r, 0.4, T + 1500) == "MC $10.0K → $4.0K (-60%, best 6.0x)" and "-50" in r["hit"].split(",")
    assert apply(r, 0.38, T + 1800) is None                                     # 5% further down: no edit
    assert r["best"] == 6.0 and abs(r["last"] - 0.38) < 1e-9 and r["shown"] == 0.4 and not r["done"]
    edge = row(shown=1.95, best=1.95, last=1.95)
    assert apply(edge, 2.0, T + 300) == "MC $10.0K → $20.0K (+100%, best 2.0x)"   # 2x is shown even on a small move
    half = row(shown=0.52, best=1.1, last=0.52)
    assert apply(half, 0.5, T + 300) == "MC $10.0K → $5.0K (-50%)"               # so is -50%
    no_mc = row(ref_mc=None)                                                   # MC unknown at the post: never a price
    assert apply(no_mc, 0.4, T + 300) == "MC -60% since this post"


def test_day_result_on_the_post():
    r = row()
    apply(r, 1.4, T + 300)
    assert apply(r, 0.38, T + DAY) == "MC $10.0K → $3.8K at 24 h (-62%)"
    assert r["done"] == 1 and abs(r["final"] - 0.38) < 1e-9
    big = row(best=2.5, last=2.5, hit="2", shown=2.5)
    assert apply(big, 1.2, T + DAY) == "MC $10.0K → $12.0K at 24 h (+20%, best 2.5x)"
    gone = row(last=0.7, best=1.2, shown=0.7)
    assert apply(gone, None, T + DAY + 5) == "MC $10.0K → $7.0K (-30%, last seen)"   # no price at 24 h: last seen
    assert gone["done"] == 1 and abs(gone["final"] - 0.7) < 1e-9
    never = row()
    assert apply(never, None, T + DAY) == "MC $10.0K → no market data at 24 h" and never["final"] is None


def test_late_check_after_the_bot_was_off():
    r = row()
    apply(r, 1.3, T + 3600)                                                  # seen in time: +30%
    late = apply(r, 8.0, T + 3 * DAY)                                         # PC asleep; first check 3 days later
    assert late == "MC $10.0K → $13.0K (+30%, last seen; bot offline at 24 h)"   # no milestone from a stale price
    assert r["late"] == 1 and abs(r["final"] - 1.3) < 1e-9
    assert set((r["hit"] or "").split(",")) <= {""} and r["best"] == 1.3
    ok = row()
    apply(ok, 1.1, T + 600)
    assert apply(ok, 0.7, T + DAY + 60) == "MC $10.0K → $7.0K at 24 h (-30%)" and not ok.get("late")   # a minute late
    off = row()
    assert apply(off, None, T + 3 * DAY) == "MC $10.0K → unknown at 24 h (bot offline)"


def test_post_lines_are_short_and_never_a_price():
    lines = [texts.mc_now(12_345, 0.4), texts.mc_now(250_000, 12.3, 15.0), texts.mc_now(None, 3.0, 3.0),
             texts.mc_day(12_345, 0.05, 2.2), texts.mc_day(None, 0.5, 1.0, fresh=False),
             texts.mc_day(12_345, None, None, late=True), texts.mc_day(12_345, 1.5, 3.0, late=True)]
    assert lines[4] == "MC -50% (last seen)" and texts.mc_day(None, 0.5) == "MC -50% at 24 h"   # no MC at the post
    for line in lines:
        assert line.startswith("MC ") and " · " not in line and len(line) <= 70, line
        assert "price" not in line.lower() and not [w for w in texts.BANNED_WORDS if w in line.lower()], line


def test_stats_counts_every_post():
    rows = [row(message_id="a", band="STRONG", hit="2,3", final=1.5, done=1),
            row(message_id="b", band="STRONG", hit="-50", final=0.2, done=1),
            row(message_id="c", band="WEAK", hit="2,3,5,-50", final=0.4, done=1),
            row(message_id="d", band="MIXED", hit="", final=None, done=1),                    # no price left
            row(message_id="e", band="STRONG", hit="2", done=0, posted=T + 5 * DAY),           # still open
            row(message_id="f", band="WEAK", hit="", final=0.9, done=1, posted=T - 30 * DAY)]  # older than a week
    st = tracking.stats(rows, T + 6 * DAY)
    a = st["all"]
    assert (a["posts"], a["finished"], a["open"]) == (6, 5, 1)
    assert (a["x2"], a["x5"], a["x10"], a["drop50"]) == (40, 20, 0, 40)      # shares of the 5 finished posts
    assert a["median"] == -35.0 and a["no_price"] == 1                        # finals -80 -60 -10 +50 -> median -35
    assert st["week"]["posts"] == 5 and st["bands"]["STRONG"]["posts"] == 3
    card = texts.stats_card(st)
    body = " ".join(v for _, v in card["fields"]) + card["description"]
    assert "losses included" in body and "every 5 minutes" in body and "still inside their first 24 h" in body
    assert "(of 4 with a market cap)" in body                                 # the median says what it leaves out
    assert "price" not in body.lower()                                        # market cap only (owner, 16 Oct)
    late = tracking.stats(rows + [row(message_id="g", final=1.2, done=1, late=1)], T + 6 * DAY)
    assert "1 finished while the bot was off" in " ".join(v for _, v in texts.stats_card(late)["fields"])
    empty = texts.stats_card(tracking.stats([], T))
    assert "No finished posts yet" in " ".join(v for _, v in empty["fields"])


def test_state_tracked_table():
    s = State(pathlib.Path(tempfile.mkdtemp()) / "state.db")
    s.add_tracked("m1", "MINT1", "50", T, 1.0, 10000.0, 80, "STRONG")
    s.add_tracked("m2", "MINT2", "50", T + 1, 2.0, 20000.0, None, "PARTIAL")
    s.update_tracked("m1", checked=T + 300, hit="2", best=2.1, last=2.1)
    act = s.active_tracked()
    assert [r["message_id"] for r in act] == ["m2", "m1"]                     # least recently checked first
    s.update_tracked("m2", done=1, final=0.5, checked=T + 600)
    assert [r["message_id"] for r in s.active_tracked()] == ["m1"] and len(s.all_tracked()) == 2
    assert s.all_tracked()[0]["hit"] == "2"
    s.update_tracked("m1", shown=2.1)
    assert s.all_tracked()[0]["shown"] == 2.1


def test_old_state_file_gets_the_shown_column():
    """The live state.db was made before 23 Oct: opening it adds the column, every row and value kept."""
    import sqlite3
    path = pathlib.Path(tempfile.mkdtemp()) / "state.db"
    db = sqlite3.connect(str(path))
    db.execute("CREATE TABLE tracked(message_id TEXT PRIMARY KEY, mint TEXT, channel TEXT, posted REAL, ref_px REAL, "
               "ref_mc REAL, score INTEGER, band TEXT, hit TEXT DEFAULT '', best REAL, last REAL, final REAL, "
               "done INTEGER DEFAULT 0, checked REAL DEFAULT 0, late INTEGER DEFAULT 0)")
    db.execute("INSERT INTO tracked(message_id, mint, channel, posted, ref_px, ref_mc, hit, best) "
               "VALUES('m1', 'MINT1', '50', 1.0, 2.0, 3.0, '2', 2.5)")
    db.commit()
    db.close()
    s = State(path)
    r = s.all_tracked()[0]
    assert (r["mint"], r["hit"], r["best"], r["shown"]) == ("MINT1", "2", 2.5, None)
    s.update_tracked("m1", shown=1.2)
    s.close()
    again = State(path)                                                       # opening again changes nothing
    assert again.all_tracked()[0]["shown"] == 1.2
    again.close()


class Resp:
    def __init__(self, status=200, data=None):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


class Session:
    def __init__(self, answer):
        self.answer, self.urls = answer, []

    def get(self, url, timeout=None):
        self.urls.append(url)
        return self.answer


def pair(mint, px, vol=1000):
    return {"baseToken": {"address": mint}, "priceUsd": str(px), "volume": {"h1": vol}}


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class Batch:
    """Answers a batched DexScreener call with a price for every coin in the URL."""
    def __init__(self):
        self.calls = 0

    def get(self, url, timeout=None):
        self.calls += 1
        mints = url.rsplit("/", 1)[1].split(",")
        return Resp(200, [pair(m, 1.0) for m in mints])


def test_tracking_keeps_pace_with_400_posts():
    from discord_bot import core
    from discord_bot.core import Runner
    from discord_bot.config import Config
    conf = Config(channels={"basic": "b", "premium": "p", "coin_scan": "s"}, premium_role="P")
    clock = Clock()
    s = State(pathlib.Path(tempfile.mkdtemp()) / "state.db")
    r = Runner(conf, s, None, None, prices=PriceClient(session=Batch(), clock=clock))
    for i in range(400):                                                      # posted an hour ago: 5-minute checks
        s.add_tracked(f"m{i}", f"MINT{i}", "b", T - 3600, 1.0, 1e4, 60, "MIXED")
    for minute in range(5):                                                   # one bot round a minute
        clock.t = minute * 60.0
        edits = r.track(T + minute * 60)
        assert len(edits) <= core.EDITS_PER_ROUND                             # Discord's edit limit is respected
    checked = [x["checked"] for x in s.active_tracked()]
    assert all(c > 0 for c in checked)                                        # every post checked within 5 minutes
    calls = r.prices.session.calls
    clock.t = 300.0
    r.track(T + 299)
    assert r.prices.session.calls == calls                                   # nothing is checked twice inside 5 min


def test_edits_wait_for_the_next_check_when_a_round_is_full():
    from discord_bot import core
    from discord_bot.core import Runner
    from discord_bot.config import Config
    conf = Config(channels={"basic": "b", "premium": "p", "coin_scan": "s"}, premium_role="P")
    s = State(pathlib.Path(tempfile.mkdtemp()) / "state.db")
    r = Runner(conf, s, None, None, prices=PriceClient(session=Batch(), clock=Clock()))
    for i in range(25):
        s.add_tracked(f"m{i}", f"MINT{i}", "b", T, 1.0, 1e4, 6, "OK")
    first = r.track(T + 60)
    assert len(first) == core.EDITS_PER_ROUND == 20
    assert first[0] == ("b", "m0", "MC $10.0K → $10.0K (+0%)")
    rows = {x["message_id"]: x for x in s.all_tracked()}
    assert sum(1 for x in rows.values() if x["shown"] is not None) == 20     # the other 5 are not marked shown
    later = r.track(T + 60 + 300)                                             # their next check: shown then
    assert sorted(m for _, m, _ in later) == sorted(m for m, x in rows.items() if x["shown"] is None)


def test_odd_api_data_never_crashes():
    pc = PriceClient(session=Session(Resp(200, [None, "x", {"baseToken": None}, pair("A", float("inf")),
                                                pair("B", float("nan")), pair("C", 0.5)])), clock=Clock())
    assert pc.prices(["A", "B", "C"]) == {"C": 0.5}


def test_price_client_batches():
    s = Session(Resp(200, [pair("A", 1.5, 10), pair("A", 1.7, 999), pair("B", 0.2), {"baseToken": {"address": "X"}}]))
    pc = PriceClient(session=s, clock=Clock())
    assert pc.prices(["A", "B", "C"]) == {"A": 1.7, "B": 0.2}                # busiest pair; unknown coins left out
    assert s.urls[0].endswith("A,B,C")
    assert PriceClient(session=Session(Resp(429, None)), clock=Clock()).prices(["A"]) is None
    try:
        pc.prices([str(i) for i in range(31)])
        raise AssertionError("more than 30")
    except ValueError:
        pass


class Routes:
    """DexScreener stand-in: answers by URL kind, and counts the calls."""
    def __init__(self, batch, token_pairs=None, pools=None):
        self.batch, self.token_pairs, self.pools, self.urls = batch, token_pairs or {}, pools or {}, []

    def get(self, url, timeout=None):
        self.urls.append(url)
        if "/token-pairs/" in url:
            return Resp(200, self.token_pairs.get(url.rsplit("/", 1)[1], []))
        if "/latest/dex/pairs/" in url:
            return Resp(200, {"pairs": [self.pools[a] for a in url.rsplit("/", 1)[1].split(",") if a in self.pools]})
        return Resp(200, self.batch)


def dpair(mint, px, vol, dex, addr, liq=1000):
    return {"baseToken": {"address": mint}, "priceUsd": str(px), "volume": {"h1": vol}, "dexId": dex,
            "pairAddress": addr, "liquidity": {"usd": liq}}


def test_graduated_coin_on_a_frozen_curve_pair_is_priced_from_its_pool():
    # 29 Oct, live: the batch answer gave the dead curve pair at the graduation price (4.12e-5); the coin's own pairs
    # list has the live pumpswap pool at 2.0e-6, plus stray pools: an empty meteora one and a thin one
    curve = dpair("G", 4.12e-5, 950.0, "pumpfun", "CURVE")         # minutes after graduation: last hour's volume still
    pool = dpair("G", 2.0e-6, 310.5, "pumpswap", "POOL")
    stray = dpair("G", 5.2e-5, 0, "meteora", "STRAY", liq=12)
    thin = dpair("G", 9e-6, 4000, "raydium", "THIN", liq=200)
    s = Routes([curve, pair("A", 1.0)], token_pairs={"G": [stray, thin, pool, curve]},
               pools={"POOL": dict(pool, priceUsd="1.5e-6")})
    clock = Clock()
    pc = PriceClient(session=s, clock=clock)
    assert pc.prices(["G", "A"]) == {"G": 4.12e-5, "A": 1.0}             # not known to have graduated: as before
    assert pc.prices(["G", "A"], graduated={"G"}) == {"G": 2.0e-6, "A": 1.0}
    assert pc.pools["G"][0] == "POOL" and sum("/token-pairs/" in u for u in s.urls) == 1
    clock.t += 300
    assert pc.prices(["G", "A"], graduated={"G"}) == {"G": 1.5e-6, "A": 1.0}   # next round: its pool, one batched call
    assert sum("/token-pairs/" in u for u in s.urls) == 1 and s.urls[-1].endswith("/POOL")
    clock.t += 1800
    pc.prices(["G"], graduated={"G"})
    assert sum("/token-pairs/" in u for u in s.urls) == 2                       # the pool is looked up again in 30 min


def test_a_graduated_coin_is_left_out_rather_than_given_the_frozen_price():
    curve = dpair("G", 4.12e-5, 0, "pumpfun", "CURVE")
    pc = PriceClient(per_min=1, burst=1, session=Routes([curve], token_pairs={"G": []}), clock=Clock())
    assert pc.prices(["G"], graduated={"G"}) == {}                              # no budget for the lookup: next round
    pc = PriceClient(session=Routes([curve], token_pairs={"G": [curve]}), clock=Clock())
    assert pc.prices(["G"], graduated={"G"}) == {}                              # no real pool found: next round


def test_a_quiet_coin_still_on_its_curve_is_looked_up_rarely_and_keeps_its_price():
    curve = dpair("Q", 3e-6, 0, "pumpfun", "CURVE")                    # no volume for an hour, not graduated
    s = Routes([curve], token_pairs={"Q": [curve]})
    clock = Clock()
    pc = PriceClient(session=s, clock=clock)
    assert pc.prices(["Q"]) == {"Q": 3e-6}                                     # no pool: the curve price, as before
    clock.t += 300
    assert pc.prices(["Q"]) == {"Q": 3e-6} and sum("/token-pairs/" in u for u in s.urls) == 1
    clock.t += 1800
    pc.prices(["Q"])
    assert sum("/token-pairs/" in u for u in s.urls) == 2                       # looked at again after 30 minutes
    clock.t += 1800 + 86400
    pc.prices(["A"])                                                          # nothing suspect: no lookups
    assert pc.pools["Q"] and len(pc.pools) == 1
    pc.prices(["Q"])
    assert len(pc.pools) == 1                                                 # old entries are dropped as it goes


def test_frozen_lookups_are_capped_and_never_cost_the_price_round():
    mints = [f"F{i}" for i in range(6)]
    s = Routes([dpair(m, 4e-5, 0, "pumpfun", "C" + m) for m in mints],
               token_pairs={m: [dpair(m, 2e-6, 5, "pumpswap", "P" + m)] for m in mints})
    pc = PriceClient(session=s, clock=Clock())
    got = pc.prices(mints, graduated=set(mints))
    assert sum("/token-pairs/" in u for u in s.urls) == 3                       # STUCK_LOOKUPS a round
    assert got == {m: 2e-6 for m in mints[:3]}                                  # the other 3 wait for the next round


def test_tracker_db_knows_which_coins_graduated():
    import sqlite3
    from discord_bot.trackerdb import TrackerDB
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    path = pathlib.Path(d.name) / "tracker.db"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE coins(mint TEXT PRIMARY KEY, created REAL, creator TEXT, name TEXT, symbol TEXT, migrated REAL)")
    db.executemany("INSERT INTO coins VALUES(?,?,?,?,?,?)", [("A", 1, "c", "a", "a", 5.0), ("B", 1, "c", "b", "b", None)])
    db.commit(); db.close()
    assert TrackerDB(path).graduated(["A", "B", "C"]) == {"A"}
    assert TrackerDB(pathlib.Path(d.name) / "missing.db").graduated(["A"]) == set() and TrackerDB(path).graduated([]) == set()
def test_a_new_post_is_checked_every_minute_for_30_minutes_and_edited_only_for_milestones():
    assert tracking.due(row(checked=T + 60), T + 120) and not tracking.due(row(checked=T + 60), T + 100)
    assert not tracking.due(row(checked=T + 1800), T + 1860)                  # after 30 min: every 5 min again
    assert tracking.due(row(checked=T + 1800), T + 2100)
    r = row()
    assert apply(r, 1.0, T + 60) is not None                                  # first check: the line goes out
    for k, px in ((2, 1.3), (3, 1.2)):                                       # same 5-min slot: MC moves aren't edited
        updates, line = tracking.check(r, px, T + 60 * k, quick=tracking.quick(r, T + 60 * k))
        assert line is None and updates["last"] == px
        r.update(updates)
    updates, line = tracking.check(r, 2.1, T + 240, quick=tracking.quick(r, T + 240))
    assert line is not None and "2" in updates["hit"].split(",")             # a new milestone is edited at once
    r.update(updates)
    updates, line = tracking.check(r, 1.0, T + 300, quick=tracking.quick(r, T + 300))
    assert not tracking.quick(r, T + 300) and line is not None              # next slot: the ordinary 10% move edit


def test_early_checks_cost_one_batched_call_a_minute():
    from discord_bot.core import Runner
    from discord_bot.config import Config
    conf = Config(channels={"basic": "b", "premium": "p", "coin_scan": "s"}, premium_role="P")
    clock = Clock()
    s = State(pathlib.Path(tempfile.mkdtemp()) / "state.db")
    r = Runner(conf, s, None, None, prices=PriceClient(session=Batch(), clock=clock))
    for i in range(13):                                                       # the most new posts seen at once
        s.add_tracked(f"m{i}", f"MINT{i}", "b", T, 1.0, 1e4, 60, "MIXED")
    for i in range(150):
        s.add_tracked(f"o{i}", f"OLD{i}", "b", T - 7200, 1.0, 1e4, 60, "MIXED")
    for minute in range(1, 11):
        clock.t = minute * 60.0
        r.track(T + minute * 60)
    young = [x for x in s.active_tracked() if x["message_id"].startswith("m")]
    assert all(x["checked"] == T + 600 for x in young)                        # checked in every round
    assert r.prices.session.calls <= 10 + 12                                  # ~1 call a round + the old posts' share


if __name__ == "__main__": run(globals())
