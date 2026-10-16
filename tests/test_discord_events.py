"""The Discord layer (discord_bot/app.py) against a fake Discord: no connection, nothing written outside temp dirs."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import asyncio
import concurrent.futures
import tempfile
import types
import aiohttp
import discord
from tests._t import run
import discord_bot.app as app
from discord_bot import texts
from discord_bot.config import Config, ConfigError, load_token
from discord_bot.core import Runner
from discord_bot.state import State

PUMP = "E9uTKRzemitCqHivuL4d4MiRtY3hYUMrGTbJpEuXpump"
T = 1_800_000_000.0
LOGS = []
app.log = lambda text: LOGS.append(text)                 # capture the bot's log lines


def forbidden():
    return discord.Forbidden(types.SimpleNamespace(status=403, reason="Forbidden"), "Missing Permissions")


class Sent:
    def __init__(self, ch, content, embed):
        self.channel, self.content, self.embed, self.deleted = ch, content, embed, False

    async def pin(self):
        if self.channel.pin_fails:
            raise forbidden()
        self.channel.pinned.append(self)

    async def delete(self):
        self.deleted = True


class Chan:
    def __init__(self, cid, name, parent=None, pin_fails=False, send_exc=None):
        self.id, self.name, self.parent, self.pin_fails, self.send_exc = cid, name, parent, pin_fails, send_exc
        self.sent, self.pinned = [], []

    async def pins(self):
        for p in list(self.pinned):
            yield p

    async def send(self, content=None, embed=None, delete_after=None):
        if self.send_exc:
            raise self.send_exc
        m = Sent(self, content, embed)
        self.sent.append(m)
        return m


class Guild:
    def __init__(self, gid, chans, owner_id=1):
        self.id, self.name, self.text_channels, self.owner_id = gid, "Candle", chans, owner_id

    def get_channel(self, cid):
        return next((c for c in self.text_channels if c.id == cid), None)


class Author:
    def __init__(self, uid=7, roles=("Member",), bot=False):
        self.id, self.bot, self.roles = uid, bot, [types.SimpleNamespace(name=r) for r in roles]


class Message:
    def __init__(self, content, ch, guild, author=None, delete_exc=None):
        self.content, self.channel, self.guild, self.author = content, ch, guild, author or Author()
        self.webhook_id, self.deleted, self.replies, self.delete_exc = None, False, [], delete_exc

    def is_system(self):
        return False

    async def delete(self):
        if self.delete_exc:
            raise self.delete_exc
        self.deleted = True

    async def reply(self, content=None, embed=None, mention_author=False, delete_after=None):
        self.replies.append((content, embed))


CONF = Config(channels={"basic": "basic", "premium": "premium", "coin_scan": "coin-scan"}, premium_role="Premium",
              exempt_roles={"Mod"}, guild=None, test_channel="bot-test", test_guard_channel="bot-test-guard")


class FakeTracker:
    def __init__(self, coins):
        self.coins = coins

    def running(self):
        return self.coins

    def coin(self, mint):
        return {"known": mint.endswith("pump"), "mint": mint}


class FreshDex:
    def __init__(self, status="ok", h1=300.0, mc=99000.0):
        self.status, self.h1, self.mc = status, h1, mc

    def lookup(self, mint):
        if self.status != "ok":
            return None, self.status
        return {"name": "Fresh Coin", "symbol": "FRSH", "mc": self.mc, "fdv": self.mc, "liq": 20000.0,
                "vol": {"h1": 50000.0}, "chg": {"m5": 10.0, "h1": self.h1}, "pc": (T - 1800) * 1000, "dex": "pumpfun",
                "soc": [], "web": 0}, "ok"


def coin(i, mint=None):
    return {"mint": mint or f"MINT{i:040d}"[:44], "symbol": f"C{i}", "name": f"Coin {i}", "age_min": 20, "mc": 20000,
            "change_h1": 150, "change_m5": 5, "vol_h1": 5000, "graduated": False}


def make_runner(coins, dex=None, test_mode=False):
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    r = Runner(CONF, State(pathlib.Path(d.name) / "state.db"), FakeTracker(coins), dex or FreshDex(), test_mode=test_mode)
    r.configure({"basic": "10", "premium": "20", "coin_scan": "30", "test": "50", "test_guard": "60"})   # as on_ready does
    return d, r


def server(**kw):
    chans = [Chan(10, "basic", **kw.get("basic", {})), Chan(20, "premium"), Chan(30, kw.get("scan_name", "coin-scan")),
             Chan(40, "general"), Chan(50, "bot-test"), Chan(60, "bot-test-guard")]
    return Guild(99, chans), {c.name: c for c in chans}


class HBot(app.Bot):
    guilds = property(lambda s: [s._g])
    user = property(lambda s: "bot#0")


async def booted(runner, guild):
    b = HBot(runner, runner.config)
    b._g = guild
    await b.on_ready()
    return b


def arun(coro):
    return asyncio.run(coro)


def fast():
    app.TICK_S, app.STOP_POLL_S = 0.02, 0.01
    app.DATA = pathlib.Path(tempfile.mkdtemp())


def test_tick_from_worker_thread():
    d, r = make_runner([coin(1)])
    with concurrent.futures.ThreadPoolExecutor(1) as pool:             # the app runs blocking work off the event loop
        posts = pool.submit(r.tick, T).result()
    assert len(posts) == 1


def test_ready_twice_one_loop_one_pin():
    fast()

    async def go():
        d, r = make_runner([])
        g, ch = server()
        b = await booted(r, g)
        await b.on_ready()
        await b.on_ready()
        loops = [t for t in asyncio.all_tasks() if "rounds" in repr(t.get_coro())]
        n_pins = sum(1 for m in ch["basic"].sent if m.content == texts.PIN_BASIC)
        for t in loops:
            t.cancel()
        return len(loops), n_pins
    assert arun(go()) == (1, 1)


def test_round_survives_errors():
    fast()

    async def go():
        d, r = make_runner([coin(1)])
        g, ch = server(basic={"send_exc": aiohttp.ClientConnectorError(None, OSError(10051, "network unreachable"))})
        b = await booted(r, g)
        await asyncio.sleep(0.1)
        alive_after_send_error = not b.rounds_task.done()
        r.tick = lambda now: (_ for _ in ()).throw(RuntimeError("boom"))     # a bug inside a round
        await asyncio.sleep(0.1)
        alive_after_bug = not b.rounds_task.done()
        b.rounds_task.cancel()
        return alive_after_send_error, alive_after_bug, r.last_error
    send_ok, bug_ok, err = arun(go())
    assert send_ok and bug_ok and err and any("boom" in line for line in LOGS)


def test_failed_pin_deletes_note():
    fast()

    async def go():
        d, r = make_runner([])
        g, ch = server(basic={"pin_fails": True})
        b = await booted(r, g)
        b.rounds_task.cancel()
        return [m.deleted for m in ch["basic"].sent if m.content == texts.PIN_BASIC]
    assert arun(go()) == [True]                                              # sent, pin refused, so removed again


def test_uncached_edit_is_guarded():
    fast()

    async def go():
        d, r = make_runner([])
        g, ch = server()
        b = await booted(r, g)
        b.rounds_task.cancel()
        m = Message(f"edited to {PUMP}", ch["general"], g)
        await b.on_raw_message_edit(types.SimpleNamespace(message=m, cached_message=None))
        same = Message(f"no change {PUMP}", ch["general"], g)
        await b.on_raw_message_edit(types.SimpleNamespace(message=same, cached_message=types.SimpleNamespace(content=same.content)))
        return m.deleted, same.deleted
    assert arun(go()) == (True, False)


def test_unresolved_coin_scan_turns_guard_off():
    fast()

    async def go():
        d, r = make_runner([])
        g, ch = server(scan_name="\U0001fa99・coin-scan")                   # the real channel has an emoji in its name
        b = await booted(r, g)
        b.rounds_task.cancel()
        m1 = Message(PUMP, ch["\U0001fa99・coin-scan"], g)
        m2 = Message(PUMP, ch["general"], g)
        await b.on_message(m1)
        await b.on_message(m2)
        return m1.deleted, m2.deleted
    assert arun(go()) == (False, False) and any("guard is OFF" in line for line in LOGS)


def test_renamed_scan_channel_still_works():
    fast()

    async def go():
        d, r = make_runner([])
        g, ch = server()
        b = await booted(r, g)
        b.rounds_task.cancel()
        ch["coin-scan"].name = "coin-scan-renamed"                          # renamed after the bot started
        m = Message(PUMP, ch["coin-scan"], g)
        await b.on_message(m)
        return m.deleted, len(m.replies)
    assert arun(go()) == (False, 1)


def test_other_server_ignored():
    fast()

    async def go():
        d, r = make_runner([])
        g, ch = server()
        b = await booted(r, g)
        b.rounds_task.cancel()
        other = Guild(12345, [Chan(70, "general")])
        m = Message(PUMP, other.text_channels[0], other)
        await b.on_message(m)
        return m.deleted, len(m.replies)
    assert arun(go()) == (False, 0)


def test_delete_failure_no_notice_and_log_has_address():
    fast()

    async def go():
        d, r = make_runner([])
        g, ch = server()
        b = await booted(r, g)
        b.rounds_task.cancel()
        bad = Message(PUMP, ch["general"], g, delete_exc=forbidden())
        await b.on_message(bad)
        notices_after_failure = len(ch["general"].sent)
        good = Message(f"ape {PUMP}", ch["general"], g)
        await b.on_message(good)
        return notices_after_failure, len(ch["general"].sent), good.deleted
    LOGS.clear()
    failed, after, deleted = arun(go())
    assert failed == 0 and after == 1 and deleted
    assert any(PUMP in line and "removed" in line for line in LOGS)


def test_ca_in_message_content():
    fast()

    async def go():
        d, r = make_runner([coin(1)])
        g, ch = server()
        b = await booted(r, g)
        await asyncio.sleep(0.1)
        b.rounds_task.cancel()
        posted = [m for m in ch["basic"].sent if m.embed is not None]
        scan = Message(PUMP, ch["coin-scan"], g)
        await b.on_message(scan)
        return posted[0].content, scan.replies[0][0]
    post_content, reply_content = arun(go())
    assert post_content == coin(1)["mint"] and reply_content == PUMP          # copyable on phones


def test_start_errors_plain():
    d = pathlib.Path(tempfile.mkdtemp())
    app.DATA = d
    app.load_config, app.load_token = (lambda: CONF), (lambda: "tok")
    for exc, words in ((discord.LoginFailure("bad"), "token"),
                       (discord.PrivilegedIntentsRequired(None), "Message Content Intent")):
        app.Bot.run = lambda self, token, log_handler=None, e=exc: (_ for _ in ()).throw(e)
        try:
            app.main()
            raise AssertionError("no error")
        except ConfigError as e:
            assert words in str(e), str(e)
        assert not (d / "bot.pid").exists()
    try:
        bad = Config(channels=CONF.channels, premium_role="Premium")       # no test channels
        app.load_config = lambda: bad
        app.main(test_mode=True)
        raise AssertionError("test mode without test channels")
    except ConfigError as e:
        assert "test_channel" in str(e)
    assert not (d / "bot.pid").exists()


def test_token_with_bom():
    root = pathlib.Path(tempfile.mkdtemp())
    (root / "secrets").mkdir()
    (root / "secrets" / "token.txt").write_bytes("﻿tok-123\r\n".encode("utf-8"))
    assert load_token(root) == "tok-123"


def test_post_uses_fresh_numbers():
    d, r = make_runner([coin(1)], dex=FreshDex(h1=300.0, mc=99000.0))
    post = r.tick(T)[0]
    assert dict(post[2]["fields"])["Market cap"] == "$99.0K" and dict(post[2]["fields"])["1h change"] == "+300%"
    d2, r2 = make_runner([coin(1)], dex=FreshDex(h1=5.0))                    # no longer rising: dropped, not posted
    assert r2.tick(T) == [] and len(r2.queue) == 0
    d3, r3 = make_runner([coin(1)], dex=FreshDex(status="busy"))             # no budget: wait, keep it queued
    assert r3.tick(T) == [] and len(r3.queue) == 1


if __name__ == "__main__": run(globals())
