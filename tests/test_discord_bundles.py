"""Launch bundles (discord_bot/bundles.py) and what the bot does with them: skip a heavy-bundled Running-now coin, show
a line on every card and scan, never wait, never stop posting when the source breaks."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import json
import tempfile
from tests._t import run
from discord_bot import bundles as B
from discord_bot import core
from discord_bot.config import load_config
from discord_bot.core import Runner
from discord_bot.limits import TtlCache
from discord_bot.sources import scan_info
from discord_bot.state import State

T = 1_800_000_000.0
MINT = "E9uTKRzemitCqHivuL4d4MiRtY3hYUMrGTbJpEuXpump"
S0 = 458977718
DEV = "DEVwallet"
GOOD = {"guild": "Candle", "channels": {"basic": "basic", "premium": "premium", "coin_scan": "coin-scan"},
        "premium_role": "Premium", "exempt_roles": ["Admin", "Mod"], "test_channel": "bot-test",
        "test_guard_channel": "bot-test-guard"}


def tr(slot, typ="buy", user="w", sol=1.0, tok=10_000_000, ts=T - 1, pos=1):
    """A pump.fun website-API trade (the shape seen 29 Oct) in block `slot`."""
    return {"ordinalKey": f"{slot}-{pos}-0-{int(ts * 1000)}", "blockId": str(slot), "txIndex": pos, "eventIndex": 0,
            "blockTimeMs": int(ts * 1000), "legIndex": 0, "side": typ, "kind": "swap", "venue": "pump",
            "trader": {"address": user}, "baseAmount": {"raw": str(round(tok * 10**6)), "decimals": 6},
            "quoteAmount": {"raw": str(round(sol * 10**9)), "decimals": 9},
            "quote": {"id": "11111111111111111111111111111111", "decimals": 9}, "valueNative": str(sol)}


def page(trades, more=False, nxt=None):
    return 200, {"trades": trades, "cursor": (nxt or "NEXT") if more else None, "source": "indexed"}


class Resp:
    def __init__(self, status, body):
        self.status_code, self.body = status, body

    def json(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


class Session:
    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    def get(self, url, params=None, **kw):
        self.calls.append((url, dict(params or {})))
        status, body = self.answers.pop(0)
        return Resp(status, body)


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class TDB:
    def __init__(self, launch=(T, DEV)):
        self.value = launch

    def launch(self, mint):
        return self.value


def client(answers, launch=(T, DEV), state=None, clock=None):
    clock = clock or Clock()
    return B.BundleClient(TDB(launch), state, session=Session(answers), clock=clock), clock


def fresh_state():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    return d, pathlib.Path(d.name) / "state.db"


# ---------------------------------------------------------------- the computation
def test_compute_same_definitions_as_the_research():
    trades = [tr(S0, user=DEV, sol=2.0, tok=60_000_000, pos=1),          # creator's launch buy
              tr(S0, user="a", sol=10.0, tok=200_000_000, pos=2),
              tr(S0 + 1, user="b", sol=5.0, tok=100_000_000), tr(S0 + 2, user="a", sol=1.0, tok=20_000_000, pos=3),
              tr(S0 + 2, typ="sell", user="c", sol=3.0, tok=50_000_000, pos=4),   # sells never count
              tr(S0 + 3, user="d", sol=9.0, tok=90_000_000)]                    # slot 3: outside the first 3 blocks
    f = B.compute(trades[::-1], DEV)                                           # order doesn't matter
    assert f["launch_slot"] == S0 and f["wallets"] == 3 and f["wallets_noncreator"] == 2
    assert f["sol"] == 18.0 and f["sol_noncreator"] == 16.0
    assert f["supply_pct"] == 38.0 and f["supply_pct_noncreator"] == 32.0
    assert B.compute([], DEV) is None


def test_creator_without_launch_buy():
    f = B.compute([tr(S0, user="a", tok=300_000_000), tr(S0 + 1, user="b", tok=200_000_000)], DEV)
    assert f["wallets"] == f["wallets_noncreator"] == 2 and f["supply_pct"] == f["supply_pct_noncreator"] == 50.0


def test_reads_from_the_creation_trade():
    c, _ = client([page([tr(S0, user=DEV, tok=50_000_000), tr(S0, user="a", tok=150_000_000)])])
    f, status = c.lookup(MINT, T)
    url, params = c.session.calls[0]
    assert status == "ok" and MINT in url and "frontend-api-v3.pump.fun" in url
    assert params == {"limit": 100, "after": "0-0-0-0"}           # oldest first from the creation trade
    assert f["supply_pct"] == 20.0 and f["wallets_noncreator"] == 1


# ---------------------------------------------------------------- paging, budget, errors
def test_launch_over_two_pages_continues_next_lookup():
    c, clock = client([page([tr(S0, user="a", tok=300_000_000)], more=True, nxt="CURSOR2"),
                       page([tr(S0 + 1, user="b", tok=100_000_000), tr(S0 + 3, user="c", tok=50_000_000)],
                            more=True, nxt="CURSOR3")])
    assert c.lookup(MINT, T) == (None, "busy")                    # first page read; never waits for the second
    clock.t += 3
    f, status = c.lookup(MINT, T + 3)                             # past the first 3 blocks: no third page needed
    assert status == "ok" and c.session.calls[1][1] == {"limit": 100, "cursor": "CURSOR2"}
    assert f["supply_pct"] == 40.0 and f["launch_slot"] == S0 and len(c.session.calls) == 2


def test_five_page_limit():
    answers = [page([tr(S0 + 1, pos=i)], more=True, nxt=f"C{i}") for i in range(6)]
    c, clock = client(answers)
    c.bucket = B.TokenBucket(600, 10, clock=clock)                # plenty of budget: only the page cap matters
    out = []
    for i in range(5):
        out.append(c.lookup(MINT, T + i)[1])
        clock.t += 3
    assert out == ["busy"] * 4 + ["error"] and len(c.session.calls) == 5   # 5 pages, then given up (not a 6th)
    assert MINT not in c.partial


def test_budget_gap_and_429_backoff():
    ok = page([tr(S0, user="a")])
    c, clock = client([ok, ok, ok, (429, {}), ok])
    assert c.lookup("M1", T)[1] == "ok"
    assert c.lookup("M2", T)[1] == "busy"                         # under 3 s since the last call
    clock.t += 3
    assert c.lookup("M2", T)[1] == "ok"                           # the burst of 2 is used up now
    clock.t += 3
    assert c.lookup("M3", T)[1] == "busy" and len(c.session.calls) == 2   # 2 a minute: no token yet
    clock.t += 30
    assert c.lookup("M3", T)[1] == "ok"
    clock.t += 30
    assert c.lookup("M4", T)[1] == "busy" and len(c.session.calls) == 4   # the 429
    clock.t += 59
    assert c.lookup("M4", T)[1] == "busy" and len(c.session.calls) == 4   # backing off for 60 s
    clock.t += 31                                                 # then an empty bucket: 30 s for the next token
    assert c.lookup("M4", T)[1] == "ok" and len(c.session.calls) == 5


def test_errors_and_unknown_coins():
    c, clock = client([(500, {}), (200, {"trades": "x"}), (200, ValueError("not json")), page([])])
    for _ in range(4):
        assert c.lookup(MINT, T)[1] == "error"
        clock.t += 31
    assert client([], launch=False)[0].lookup(MINT, T) == (None, "unknown")    # the tracker never saw it launch
    assert client([], launch=None)[0].lookup(MINT, T) == (None, "error")       # tracker database unreadable


def test_answers_not_from_the_index_are_errors():
    bad = [(200, {"trades": [tr(S0)], "cursor": None, "source": "vendor"}),       # not pump.fun's own index
           (200, {"trades": [tr(S0)], "source": "indexed"}),                     # no cursor key
           (200, {"trades": [], "cursor": "C", "source": "indexed"}),            # empty page that says there is more
           (410, {"message": "deprecated"}), (503, {"degraded_lanes": ["trade_api.list_trades"]})]
    c, clock = client(bad)
    for _ in bad:
        assert c.lookup(MINT, T) == (None, "error")
        clock.t += 31


def test_non_swap_events_and_odd_sol_quotes():
    usdc = dict(tr(S0, user="a", tok=100_000_000), quote={"id": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"},
                valueNative="2.5")
    other = dict(tr(S0, user="b"), kind="migrate")
    c, _ = client([page([usdc, other])])
    f, status = c.lookup(MINT, T)
    assert status == "ok" and f["wallets"] == 1 and f["sol"] == 2.5 and f["supply_pct"] == 10.0


def test_cache_survives_a_restart_and_is_never_refetched():
    d, path = fresh_state()
    st = State(path)
    c, clock = client([page([tr(S0, user="a", tok=620_000_000)])], state=st)
    assert c.lookup(MINT, T)[0]["supply_pct"] == 62.0
    assert c.lookup(MINT, T + 999)[1] == "ok" and len(c.session.calls) == 1
    st.close()
    st2 = State(path)                                             # restart: a new client, a session that must not be used
    c2, _ = client([], state=st2)
    f, status = c2.lookup(MINT, T + 5000)
    assert status == "ok" and f["supply_pct"] == 62.0 and c2.session.calls == []
    st2.close()


# ---------------------------------------------------------------- the Running-now round
class FakeTracker:
    def __init__(self, coins):
        self.coins = coins

    def running(self):
        return self.coins

    def coin(self, mint):
        return {"known": True, "mint": mint}


class FakeDex:
    def lookup(self, mint):
        return {"name": "Coin", "symbol": "C", "px": "0.00003", "mc": 30000.0, "vol": {"h1": 9000.0},
                "chg": {"m5": 4.0, "h1": 160.0}, "pc": (T - 1200) * 1000, "dex": "pumpfun", "soc": [], "web": 0}, "ok"


class FakeBundles:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), 0

    def lookup(self, mint, now):
        self.calls += 1
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


def coin(i):
    return {"mint": f"MINT{i:040d}"[:44], "symbol": f"C{i}", "name": f"Coin {i}", "mc": 30000}


def runner(bundles, coins=None):
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    root = pathlib.Path(d.name)
    (root / "config.json").write_text(json.dumps(GOOD))
    r = Runner(load_config(root), State(root / "state.db"), FakeTracker(coins or [coin(1)]), FakeDex(),
               bundles=bundles)
    r.configure({"basic": "10", "premium": "20", "coin_scan": "30", "test": "50", "test_guard": "60"})
    return d, r


def facts(pct):
    return {"wallets": 11, "wallets_noncreator": 10, "sol": 81.3, "sol_noncreator": 70.2, "supply_pct": pct,
            "supply_pct_noncreator": pct - 1}


def field(embed, name):
    return next((v for n, v in embed["fields"] if n == name), None)


def skip_mode(fn):
    """Run a test with BUNDLE_SKIP = True (the default is warn-only since the owner's 20 Oct choice)."""
    def wrapped():
        old = core.BUNDLE_SKIP
        core.BUNDLE_SKIP = True
        try:
            fn()
        finally:
            core.BUNDLE_SKIP = old
    return wrapped


def test_default_is_warn_only():
    assert core.BUNDLE_SKIP is False
    d, r = runner(FakeBundles((facts(78.4), "ok")))
    out = r.tick(T)
    assert [a[0] for a in out] == ["post", "watch"] and "⚠️ Heavy launch bundles: 78% of supply" in out[0][2]["description"]


def card_line(embed, start):
    """A line of the short Running-now card (20 Oct: the post is a few lines, no fields)."""
    return next((x for x in (embed.get("description") or "").split("\n") if x.startswith(start)), None)


@skip_mode
def test_tick_skips_at_50_and_never_refetches():
    b = FakeBundles((facts(50.0), "ok"))
    d, r = runner(b)
    out = r.tick(T)
    assert len(out) == 1 and out[0][0] == "skip" and out[0][3] == coin(1)["mint"]
    assert out[0][4]["log"] == f"skipped {coin(1)['mint']}: launch bundles 50% of supply"
    assert r.counts["posts"] == 0 and r.record() == [] and len(r.queue) == 0
    assert r.tick(T + 300) == [] and b.calls == 1                 # offered again: not queued, not measured again
    assert r.state.skipped_since(coin(1)["mint"], T - 1) and not r.state.posted_since(coin(1)["mint"], T - 1)
    assert r.tick(T + 86400 + 60)[0][0] == "skip"                 # a day later it may be looked at again


def test_tick_posts_at_49_9_with_the_bundle_line():
    d, r = runner(FakeBundles((facts(49.9), "ok")))
    out = r.tick(T)
    assert out[0][0] == "post"
    assert card_line(out[0][2], "Bundles:") == "Bundles: 50% of supply in launch blocks (11 wallets)"
    assert card_line(out[0][2], "⚠️ Heavy launch bundles") is None             # under 50: no warning


def test_tick_busy_keeps_the_coin_queued():
    b = FakeBundles((None, "busy"), (None, "busy"), (facts(10.0), "ok"))
    d, r = runner(b)
    assert r.tick(T) == [] and len(r.queue) == 1
    assert r.tick(T + 60) == [] and len(r.queue) == 1
    out = r.tick(T + 120)
    assert out[0][0] == "post" and out[0][3] == coin(1)["mint"]


def test_tick_error_three_rounds_then_posts_with_couldnt_check():
    b = FakeBundles((None, "error"))
    d, r = runner(b)
    assert r.tick(T) == [] and r.tick(T + 60) == []
    out = r.tick(T + 120)
    assert out[0][0] == "post" and card_line(out[0][2], "Bundles:") == "Bundles: couldn't check" and b.calls == 3
    d2, r2 = runner(FakeBundles((None, "unknown")))
    r2.tick(T), r2.tick(T + 60)
    out = r2.tick(T + 120)
    assert out[0][0] == "post" and card_line(out[0][2], "Bundles:") == "Bundles: couldn't check"


def test_unavailable_posts_at_once_with_couldnt_check():
    """2 Nov 2026: pump.fun paused after Cloudflare challenges -- no 3-round wait for a source known to be down."""
    b = FakeBundles((None, "unavailable"))
    d, r = runner(b)
    out = r.tick(T)
    assert out[0][0] == "post" and card_line(out[0][2], "Bundles:") == "Bundles: couldn't check" and b.calls == 1


class ChResp(Resp):
    def __init__(self, status, body, headers=None):
        super().__init__(status, body)
        self.headers = headers or {}


class ChSession(Session):
    def get(self, url, params=None, **kw):
        self.calls.append((url, dict(params or {})))
        a = self.answers.pop(0)
        return a if isinstance(a, ChResp) else Resp(*a)


def test_cloudflare_challenges_pause_the_client_then_hourly_test_call():
    ch = ChResp(403, ValueError("html"), {"Cf-Mitigated": "challenge", "Server": "cloudflare"})
    ok = page([tr(S0, user="a")])
    clock = Clock()
    c = B.BundleClient(TDB(), None, session=ChSession([ch] * 6 + [ok]), clock=clock)
    got = []
    for i in range(B.CHALLENGE_TRIP):
        got.append(c.lookup(f"M{i}", T)[1])
        clock.t += 31
    assert got == ["error"] * 4 + ["unavailable"] and len(c.session.calls) == 5
    assert c.lookup("M9", T) == (None, "unavailable") and len(c.session.calls) == 5      # paused: no call
    clock.t += B.CHALLENGE_PAUSE_S
    assert c.lookup("M9", T) == (None, "unavailable") and len(c.session.calls) == 6      # hourly test, challenged
    clock.t += B.CHALLENGE_PAUSE_S
    assert c.lookup("M9", T)[1] == "ok" and len(c.session.calls) == 7                     # answers again: resumed
    assert c.paused_until == 0.0 and c.challenges == 0


def test_warn_only_mode_posts_with_a_red_flag():
    old = core.BUNDLE_SKIP
    core.BUNDLE_SKIP = False
    try:
        d, r = runner(FakeBundles((facts(78.4), "ok")))
        out = r.tick(T)
    finally:
        core.BUNDLE_SKIP = old
    assert out[0][0] == "post"
    assert card_line(out[0][2], "Bundles:") == "Bundles: 78% of supply in launch blocks (11 wallets)"
    warn = [x for x in out[0][2]["description"].split("\n") if x.startswith("⚠️")]
    assert warn[0] == "⚠️ Heavy launch bundles: 78% of supply in the first 3 blocks"   # first, one short line


def test_no_bundle_client_means_no_line():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    root = pathlib.Path(d.name)
    (root / "config.json").write_text(json.dumps(GOOD))
    r = Runner(load_config(root), State(root / "state.db"), FakeTracker([coin(1)]), FakeDex())
    r.configure({"basic": "10", "premium": "20", "coin_scan": "30", "test": "50", "test_guard": "60"})
    assert card_line(r.tick(T)[0][2], "Bundles") is None


# ---------------------------------------------------------------- scans
def test_scan_line_flag_and_busy():
    heavy = scan_info(MINT, FakeTracker([]), FakeDex(), TtlCache(60), T, bundles=FakeBundles((facts(62.1), "ok")))
    assert field(heavy, "Launch bundles").startswith("11 wallets bought 62% of supply in the first 3 blocks")
    assert "• Heavy launch bundles: 62% of supply in the first 3 blocks" in field(heavy, "Risk flags")
    busy = scan_info(MINT, FakeTracker([]), FakeDex(), TtlCache(60), T, bundles=FakeBundles((None, "busy")))
    assert field(busy, "Launch bundles") == "Couldn't check right now."
    small = scan_info(MINT, FakeTracker([]), FakeDex(), TtlCache(60), T,
                      bundles=FakeBundles(({"wallets": 1, "wallets_noncreator": 0, "sol": 0.4, "sol_noncreator": 0,
                                            "supply_pct": 1.2, "supply_pct_noncreator": 0}, "ok")))
    assert field(small, "Launch bundles") == ("1 wallet bought 1% of supply in the first 3 blocks "
                                              "(0.4 SOL, 0.0 SOL by non-creator wallets)")


# ---------------------------------------------------------------- review fixes (19 Oct)
class BrokenState:
    def get_bundle(self, mint):
        raise OSError("disk gone")

    def put_bundle(self, mint, facts, ts):
        raise OSError("disk full")

    def skip_bundled(self, mint, ts):
        raise OSError("disk full")


def test_odd_answers_never_raise():
    bad_slot = dict(tr(S0), blockId="abc")
    bad_sol = dict(tr(S0), quoteAmount={"raw": "lots", "decimals": 9})
    bad_time = dict(tr(S0), blockTimeMs="yesterday")
    bad_side = dict(tr(S0), side="swap")
    c, clock = client([page([bad_slot]), page([bad_sol]), page([bad_time]), page([bad_side]), page(["not a trade"])])
    for _ in range(5):
        assert c.lookup(MINT, T) == (None, "error")
        clock.t += 31
    assert c.partial == {} and len(c.session.calls) == 5


def test_short_timeout():
    seen = {}

    class S(Session):
        def get(self, url, params=None, **kw):
            seen.update(kw)
            return super().get(url, params, **kw)
    c = B.BundleClient(TDB(), session=S([page([tr(S0)])]), clock=Clock())
    c.lookup(MINT, T)
    connect, read = seen["timeout"]
    assert connect + read <= 10


def test_state_db_trouble_still_measures():
    c, _ = client([page([tr(S0, user="a", tok=100_000_000)])], state=BrokenState())
    f, status = c.lookup(MINT, T)
    assert status == "ok" and f["supply_pct"] == 10.0
    assert c.lookup(MINT, T) == (f, "ok") and len(c.session.calls) == 1     # remembered in memory


def test_damaged_saved_row_is_measured_again():
    d, path = fresh_state()
    st = State(path)
    st.put(f"bundle:{MINT}", '{"wallets": "x"}')
    c, _ = client([page([tr(S0, user="a", tok=100_000_000)])], state=st)
    assert c.lookup(MINT, T)[0]["supply_pct"] == 10.0 and len(c.session.calls) == 1
    st.close()


def test_odd_tracker_row_is_unreadable_not_unknown():
    import sqlite3
    from discord_bot.trackerdb import TrackerDB
    p = pathlib.Path(tempfile.mkdtemp()) / "tracker.db"
    db = sqlite3.connect(p)
    db.execute("CREATE TABLE coins(mint TEXT PRIMARY KEY, created, creator TEXT)")
    db.execute("INSERT INTO coins VALUES(?,?,?)", (MINT, "soon", "dev"))
    db.commit()
    db.close()
    assert TrackerDB(p).launch(MINT) is None
    c = B.BundleClient(TrackerDB(p), session=Session([]), clock=Clock())
    assert c.lookup(MINT, T) == (None, "error")


@skip_mode
def test_skip_survives_a_state_write_failure():
    d, r = runner(FakeBundles((facts(70.0), "ok")))
    r.state.skip_bundled = BrokenState().skip_bundled
    out = r.tick(T)
    assert out[0][0] == "skip" and out[0][4]["log"].endswith("(state.db write failed)")


def test_busy_for_6_rounds_posts_with_couldnt_check():
    """pump.fun throttling for a long time must not stop the calls (a busy head coin would block the queue)."""
    b = FakeBundles((None, "busy"))
    d, r = runner(b, coins=[coin(1), coin(2)])
    for i in range(5):
        assert r.tick(T + 60 * i) == []
    out = r.tick(T + 300)
    assert out[0][0] == "post" and out[0][3] == coin(1)["mint"] and b.calls == 6
    assert card_line(out[0][2], "Bundles:") == "Bundles: couldn't check"


def test_busy_and_error_rounds_are_counted_separately():
    b = FakeBundles((None, "busy"), (None, "error"), (None, "busy"), (None, "error"), (None, "busy"),
                    (None, "error"))
    d, r = runner(b)
    assert [r.tick(T + 60 * i) for i in range(5)] == [[]] * 5
    assert r.tick(T + 300)[0][0] == "post"                        # the 3rd error, not the 3rd non-ok round


@skip_mode
def test_test_mode_skips_and_posts_in_the_test_channel():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    root = pathlib.Path(d.name)
    (root / "config.json").write_text(json.dumps(GOOD))
    r = Runner(load_config(root), State(root / "state.db"), FakeTracker([coin(1), coin(2)]), FakeDex(), test_mode=True,
               bundles=FakeBundles((facts(80.0), "ok"), (facts(20.0), "ok")))
    r.configure({"basic": "10", "premium": "20", "coin_scan": "30", "test": "50", "test_guard": "60"})
    assert r.tick(T)[0][0] == "skip"
    out = r.tick(T + 60)                                          # a skip isn't a post: no 2-minute wait
    assert out[0][0] == "post" and out[0][1] == "50" and out[0][3] == coin(2)["mint"]


def test_cards_stay_inside_discord_limits():
    from discord_bot import cards
    d = {"name": "N" * 80, "symbol": "S" * 20, "px": "0.00003", "mc": 30000.0, "liq": 9000,
         "vol": {"m5": 1e6, "h1": 9e6}, "chg": {"m5": 4.0, "h1": 999.0, "h24": 99999.0},
         "tx": {"m5": {"buys": 12345, "sells": 23456}, "h1": {"buys": 123456, "sells": 234567}},
         "pc": (T - 1200) * 1000, "soc": [1, 2, 3], "web": 1}
    s = {"mint_off": False, "freeze_off": False, "lp_locked_pct": 12, "top1": 55.5, "top10": 99.9, "holders": 123456,
         "linked": 99, "creator_pct": 45.6, "dangers": ["D" * 60] * 40, "liq_usd": 9000, "pool_quote_usd": 4500}
    f = {"seen": True, "created": T - 600, "graduated_at": T - 300, "creator_launches_24h": 99, "same_name_1h": 99}
    b = {"wallets": 999, "wallets_noncreator": 998, "sol": 99999.9, "sol_noncreator": 99999.9, "supply_pct": 99.99,
         "supply_pct_noncreator": 99.9}
    for kind in ("post", "scan"):
        e, _ = cards.build(kind, MINT, d, s, "ok", f, T, notes=["x" * 300] * 3, tracker={"known": True, "peak_m5": 9},
                           bundle=b, bundle_status="ok")
        total = len(e["title"]) + len(e["description"]) + len(e["footer"]) + sum(len(n) + len(v) for n, v in e["fields"])
        assert total <= 6000 and len(e["fields"]) <= 25 and all(len(v) <= 1024 for _, v in e["fields"])
        line = field(e, "Launch bundles") if kind == "scan" else card_line(e, "Bundles:")
        assert line and len(line) <= 160                              # short enough for a phone
        if kind == "post":                                            # the short card: a few short lines
            assert [n for n, _ in e["fields"]] == ["Contract address"] and total <= 1300
            assert len(e["description"].split("\n")) <= 10                # 26 Oct: + the guess line
            assert all(len(x) <= 110 for x in e["description"].split("\n"))


def test_crowded_coins_are_only_logged_in_watch_mode():
    class Safe:
        def __init__(self, holders):
            self.holders = holders

        def lookup(self, mint, now):
            return {"holders": self.holders, "mint_off": True, "freeze_off": True, "on_curve": True}, "ok"
    assert core.CROWD_SKIP is False and core.CROWD_HOLDERS == 145
    d, r = runner(FakeBundles((facts(10.0), "ok")))
    r.safety = Safe(145)
    out = r.tick(T)
    assert [a[0] for a in out] == ["post", "watch", "watch"]          # posted as usual, plus the two log lines
    assert out[1][4]["log"] == f"holders {coin(1)['mint']}: 145 (rugcheck)"
    assert out[2][4]["log"] == f"would skip {coin(1)['mint']}: crowded (145 holders)"
    d2, r2 = runner(FakeBundles((facts(10.0), "ok")))
    r2.safety = Safe(144)
    out = r2.tick(T)                                                  # under the line: only the holder count
    assert [a[0] for a in out] == ["post", "watch"] and out[1][4]["log"] == f"holders {coin(1)['mint']}: 144 (rugcheck)"
    d3, r3 = runner(FakeBundles((facts(10.0), "ok")))
    r3.safety = Safe(None)
    out = r3.tick(T)                                                  # no holder count: said so
    assert [a[0] for a in out] == ["post", "watch"] and out[1][4]["log"] == f"holders {coin(1)['mint']}: n/a (rugcheck)"
    old = core.CROWD_SKIP
    core.CROWD_SKIP = True                                            # the switch, once the cut is checked live
    try:
        d4, r4 = runner(FakeBundles((facts(10.0), "ok")), coins=[coin(1), coin(2)])
        r4.safety = Safe(3000)
        out = r4.tick(T)
    finally:
        core.CROWD_SKIP = old
    assert [a[0] for a in out] == ["skip"] and out[0][4]["log"] == f"skipped {coin(1)['mint']}: crowded (3,000 holders)"
    assert r4.state.skipped_since(coin(1)["mint"], T - 1) and r4.counts["posts"] == 0


class CurveDex:
    """A launch-curve ("pumpfun") or graduated coin with a chosen 1 h volume."""
    def __init__(self, vol, dex="pumpfun", mc=100000.0):
        self.vol, self.dex, self.mc = vol, dex, mc

    def lookup(self, mint):
        return {"name": "Coin", "symbol": "C", "px": "0.0001", "mc": self.mc, "vol": {"h1": self.vol},
                "chg": {"m5": 4.0, "h1": 900.0}, "pc": (T - 300) * 1000, "dex": self.dex, "soc": [], "web": 0}, "ok"


def test_unbacked_curve_price_is_skipped_at_19_9_posted_at_20():
    b = FakeBundles((facts(10.0), "ok"))
    d, r = runner(b, coins=[coin(1), coin(2)])
    r.dex = CurveDex(19900.0)
    out = r.tick(T)
    assert [a[0] for a in out] == ["skip"] and b.calls == 0           # skipped before any bundle call
    assert out[0][4]["log"] == f"skipped {coin(1)['mint']}: price not backed by trading (1h vol $19.9K vs MC $100.0K)"
    assert r.counts["posts"] == 0 and r.record() == [] and r.state.skipped_since(coin(1)["mint"], T - 1)
    assert not r.state.posted_since(coin(1)["mint"], T - 1)
    r.dex = CurveDex(20000.0)
    out = r.tick(T + 60)                                              # not a post: no 2-minute wait for the next coin
    assert out[0][0] == "post" and out[0][3] == coin(2)["mint"]
    r.queue.offer([coin(1)], T + 120)
    assert coin(1)["mint"] not in [c["mint"] for _, c in r.queue.q]   # not offered again for a day


def test_unbacked_only_for_curve_coins():
    for dex in ("pumpswap", "raydium", None):
        d, r = runner(FakeBundles((facts(10.0), "ok")))
        r.dex = CurveDex(5000.0, dex=dex)
        assert r.tick(T)[0][0] == "post", dex                        # thin volume elsewhere: posted as usual
    old = core.UNBACKED_SKIP
    core.UNBACKED_SKIP = False
    try:
        d, r = runner(FakeBundles((facts(10.0), "ok")))
        r.dex = CurveDex(5000.0)
        post = r.tick(T)[0]
    finally:
        core.UNBACKED_SKIP = old
    assert post[0] == "post" and "⚠️ Price barely traded: 1h volume $5.0K vs MC $100.0K" in post[2]["description"]
    assert post[4]["band"] == "weak" and post[4]["score"] is None # never rated above Weak


def test_scan_flags_an_unbacked_price_and_caps_the_rating():
    thin = scan_info(MINT, FakeTracker([]), CurveDex(3100.0, mc=166677.0), TtlCache(60), T,
                     bundles=FakeBundles((facts(10.0), "ok")))
    assert "• Price barely traded: 1h volume $3.1K vs MC $166.7K" in field(thin, "Risk flags")
    assert thin["title"].endswith("Weak") and "/10" not in thin["title"]
    fine = scan_info(MINT, FakeTracker([]), CurveDex(40000.0, mc=166677.0), TtlCache(60), T,
                     bundles=FakeBundles((facts(10.0), "ok")))
    assert "Price barely traded" not in (field(fine, "Risk flags") or "")


def test_missing_launch_block_is_an_error_not_wrong_facts():
    """pump.fun's website list lacks some coins' creation block: without the creator's launch buy (initial_buy tokens)
    the first 3 blocks would be measured from the wrong block -- no facts instead."""
    class WithBuy(TDB):
        def __init__(self, ib): super().__init__(); self.ib = ib
        def initial_buy(self, mint): return self.ib
    trades = [tr(S0, user=DEV, tok=60_000_000), tr(S0, user="a", tok=140_000_000), tr(S0 + 3, user="b")]
    ok = B.BundleClient(WithBuy(60_000_000.0), session=Session([page(trades)]), clock=Clock())
    assert ok.lookup(MINT, T)[1] == "ok"
    gone = B.BundleClient(WithBuy(55_555_555.0), session=Session([page(trades)]), clock=Clock())
    assert gone.lookup(MINT, T) == (None, "error") and MINT not in gone.known
    none = B.BundleClient(WithBuy(None), session=Session([page(trades)]), clock=Clock())
    assert none.lookup(MINT, T)[1] == "ok"                                  # no launch buy known: nothing to check


if __name__ == "__main__": run(globals())
