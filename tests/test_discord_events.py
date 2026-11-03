"""The Discord layer (discord_bot/app.py) against a fake Discord: no connection, nothing written outside temp dirs."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import asyncio
import concurrent.futures
import dataclasses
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


def not_found():
    return discord.NotFound(types.SimpleNamespace(status=404, reason="Not Found"), "Unknown")


NEXT_ID = [1000]
CHECK = "✅"


class Sent:
    def __init__(self, ch, content, embed):
        NEXT_ID[0] += 1
        self.id, self.channel, self.content, self.embed, self.deleted = NEXT_ID[0], ch, content, embed, False
        self.reactions, self.bot_reactions, self.edits = [], [], 0

    async def pin(self):
        if self.channel.pin_fails:
            raise forbidden()
        self.channel.pinned.append(self)

    async def delete(self):
        self.deleted = True

    async def add_reaction(self, emoji):
        if emoji not in self.bot_reactions:                                    # like Discord: once per emoji
            self.bot_reactions.append(emoji)

    @property
    def embeds(self):
        return [self.embed] if self.embed is not None else []

    async def edit(self, **kw):                                                # like discord.py: only what's given changes
        if "content" in kw:
            self.content = kw["content"]
        if "embed" in kw:
            self.embed = kw["embed"]
        self.edits += 1


class Reaction:
    def __init__(self, emoji, users):
        self.emoji, self._users = emoji, users

    async def users(self):
        for u in self._users:
            yield u


class Chan:
    def __init__(self, cid, name, parent=None, pin_fails=False, send_exc=None):
        self.id, self.name, self.parent, self.pin_fails, self.send_exc = cid, name, parent, pin_fails, send_exc
        self.sent, self.pinned = [], []

    async def pins(self):
        for p in list(self.pinned):
            yield p

    async def send(self, content=None, embed=None, delete_after=None, reference=None, mention_author=None):
        if self.send_exc:
            raise self.send_exc
        m = Sent(self, content, embed)
        m.reference = reference
        self.sent.append(m)
        return m

    def get_partial_message(self, mid):
        return types.SimpleNamespace(to_reference=lambda fail_if_not_exists=True: ("ref", mid, fail_if_not_exists))

    async def fetch_message(self, mid):
        m = next((s for s in self.sent if s.id == mid and not s.deleted), None)
        if m is None:
            raise not_found()
        return m


class Role:
    def __init__(self, rid, name, position, **perms):
        self.id, self.name, self.position = rid, name, position
        self.permissions = types.SimpleNamespace(**perms)


def default_roles():
    return [Role(1, "@everyone", 0), Role(2, "Candled BOT", 5), Role(3, "member", 3), Role(4, "OWNER", 9)]


class Member:
    def __init__(self, uid, roles=(), bot=False, exc=None):
        self.id, self.bot, self.roles, self.calls, self.exc = uid, bot, list(roles), [], exc

    async def add_roles(self, role, reason=None):
        self.calls.append(("add", role.name))
        if self.exc:
            raise self.exc
        self.roles.append(role)

    async def remove_roles(self, role, reason=None):
        self.roles = [r for r in self.roles if r.id != role.id]
        self.calls.append(("remove", role.name))


class Guild:
    def __init__(self, gid, chans, owner_id=1, roles=None, members=(), bot_top=5, manage_roles=True):
        self.id, self.name, self.text_channels, self.owner_id = gid, "Candle", chans, owner_id
        self.roles = default_roles() if roles is None else roles
        self.members = {m.id: m for m in members}
        self.me = types.SimpleNamespace(top_role=types.SimpleNamespace(position=bot_top),
                                        guild_permissions=types.SimpleNamespace(manage_roles=manage_roles))

    def get_channel(self, cid):
        return next((c for c in self.text_channels if c.id == cid), None)

    def get_role(self, rid):
        return next((r for r in self.roles if r.id == rid), None)

    async def kick(self, user, reason=None):
        if getattr(self, "kick_exc", None):
            raise self.kick_exc
        self.kicked = getattr(self, "kicked", []) + [(user.id, reason)]

    async def fetch_member(self, uid):
        if uid not in self.members:
            raise not_found()                                                  # left the server
        return self.members[uid]


class Author:
    def __init__(self, uid=7, roles=("Member",), bot=False):                  # roles: names, or Role objects (with ids)
        self.id, self.bot = uid, bot
        self.roles = [r if isinstance(r, Role) else types.SimpleNamespace(name=r) for r in roles]


POT = "\U0001f36fhoneypot"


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
GATE = Config(channels=CONF.channels, premium_role="Premium", exempt_roles={"Mod"}, guild=None, test_channel="bot-test",
              test_guard_channel="bot-test-guard", verify_channel="rules", verify_role="member")
TRAP = Config(channels=CONF.channels, premium_role="Premium", exempt_roles={"Mod"}, guild=None, test_channel="bot-test",
              test_guard_channel="bot-test-guard", honeypot_channel=POT)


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
        return {"name": "Fresh Coin", "symbol": "FRSH", "px": "0.001", "mc": self.mc, "fdv": self.mc, "liq": 20000.0,
                "vol": {"h1": 50000.0}, "chg": {"m5": 10.0, "h1": self.h1}, "pc": (T - 1800) * 1000, "dex": "pumpfun",
                "soc": [], "web": 0}, "ok"


def coin(i, mint=None):
    return {"mint": mint or f"MINT{i:040d}"[:44], "symbol": f"C{i}", "name": f"Coin {i}", "age_min": 20, "mc": 30000,
            "change_h1": 150, "change_m5": 5, "vol_h1": 5000, "graduated": False}


class FakePrices:
    def __init__(self, factor):
        self.factor = factor

    def prices(self, mints, graduated=()):
        return {m: 0.001 * self.factor for m in mints}


def make_runner(coins, dex=None, test_mode=False, conf=CONF, prices=None):
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    r = Runner(conf, State(pathlib.Path(d.name) / "state.db"), FakeTracker(coins), dex or FreshDex(), test_mode=test_mode,
               prices=prices)
    r.configure({"basic": "10", "premium": "20", "coin_scan": "30", "test": "50", "test_guard": "60"})   # as on_ready does
    return d, r


def server(**kw):
    chans = [Chan(10, "basic", **kw.get("basic", {})), Chan(20, "premium"), Chan(30, kw.get("scan_name", "coin-scan")),
             Chan(40, "general"), Chan(50, "bot-test"), Chan(60, "bot-test-guard"), Chan(80, "rules", **kw.get("rules", {})),
             Chan(90, POT)]
    return Guild(99, chans, **kw.get("guild", {})), {c.name: c for c in chans}


BOT_ID = 900


class HBot(app.Bot):
    guilds = property(lambda s: [s._g])
    user = property(lambda s: types.SimpleNamespace(id=BOT_ID, name="bot"))

    async def sync_commands(self):                                             # never talk to the real Discord
        self.synced = True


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
        posts = [a for a in pool.submit(r.tick, T).result() if a[0] == "post"]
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


def test_ca_only_inside_the_card():
    fast()                                                                     # owner, 16 Oct: no CA line above the card

    async def go():
        d, r = make_runner([coin(1)])
        g, ch = server()
        b = await booted(r, g)
        await until(lambda: any(m.embed is not None for m in ch["basic"].sent))
        b.rounds_task.cancel()
        posted = [m for m in ch["basic"].sent if m.embed is not None]
        scan = Message(PUMP, ch["coin-scan"], g)
        await b.on_message(scan)
        return posted[0], scan.replies[0]
    post, (reply_content, reply_embed) = arun(go())
    assert post.content == coin(1)['mint'] and reply_content == PUMP            # exactly the bare address: phone copy
    # owner, 23 Oct: the bare address above the card for phones AND the old box inside it for computers
    assert [f.name for f in post.embed.fields] == ["Contract address"] and coin(1)['mint'] in post.embed.fields[0].value
    assert coin(1)['mint'] not in (post.embed.description or "")
    assert PUMP in reply_embed.fields[0].value                                # the scan reply keeps its address box
    assert not any(f.inline for f in reply_embed.fields)                      # one per line


def test_start_errors_plain():
    d = pathlib.Path(tempfile.mkdtemp())
    app.DATA = d
    app.load_config, app.load_token = (lambda: CONF), (lambda: "tok")
    started = []
    app.older.start = lambda data, log: started.append(data)      # no real shadow thread (network) in tests
    for exc, words in ((discord.LoginFailure("bad"), "token"),
                       (discord.PrivilegedIntentsRequired(None), "Message Content Intent")):
        app.Bot.run = lambda self, token, log_handler=None, e=exc: (_ for _ in ()).throw(e)
        try:
            app.main()
            raise AssertionError("no error")
        except ConfigError as e:
            assert words in str(e), str(e)
        assert not (d / "bot.pid").exists()
    assert started == [d, d]                                       # the shadow check starts with the bot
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


def click(guild, message_id, user_id, member=None, emoji=CHECK):
    return types.SimpleNamespace(guild_id=guild.id, message_id=message_id, user_id=user_id, emoji=emoji, member=member)


async def gated(runner, guild):
    b = await booted(runner, guild)
    b.rounds_task.cancel()
    await b.gate_task
    return b


def gate_msgs(ch):
    return [m for m in ch["rules"].sent if m.content == texts.VERIFY_MESSAGE and not m.deleted]


def test_gate_posts_once_with_checkmark():
    fast()

    async def go():
        d, r = make_runner([], conf=GATE)
        g, ch = server()
        await gated(r, g)
        first = gate_msgs(ch)
        await gated(r, g)                                                      # a restart finds the same message
        return first, gate_msgs(ch), r.status_line(T)
    first, again, status = arun(go())
    assert len(first) == 1 and first[0].bot_reactions == [CHECK] and again == first
    assert "gate=on" in status


def test_gate_reposts_when_deleted_and_fixes_old_text():
    fast()

    async def go():
        d, r = make_runner([], conf=GATE)
        g, ch = server()
        await gated(r, g)
        gate_msgs(ch)[0].deleted = True                                        # someone deleted the verify message
        await gated(r, g)
        new = gate_msgs(ch)
        new[0].content = "old wording"                                         # text changed in a later version
        await gated(r, g)
        return len(new), new[0].content, new[0].edits, len(ch["rules"].sent)
    assert arun(go()) == (1, texts.VERIFY_MESSAGE, 1, 2)


def test_gate_click_gives_and_unclick_takes():
    fast()

    async def go():
        sam = Member(7)
        d, r = make_runner([], conf=GATE)
        g, ch = server(guild={"members": [sam]})
        b = await gated(r, g)
        mid = gate_msgs(ch)[0].id
        await b.on_raw_reaction_add(click(g, mid, 7, member=sam))
        after_click = [x.name for x in sam.roles]
        await b.on_raw_reaction_add(click(g, mid, 7, member=sam))             # a second click changes nothing
        await b.on_raw_reaction_remove(click(g, mid, 7))                       # Discord sends no member on removal
        after_unclick = [x.name for x in sam.roles]
        await b.on_raw_reaction_add(click(g, mid, 7, member=sam, emoji="❌"))   # another emoji
        await b.on_raw_reaction_add(click(g, mid + 1, 7, member=sam))         # another message
        other = Guild(12345, [Chan(70, "rules")], members=[sam])               # another server
        await b.on_raw_reaction_add(click(other, mid, 7, member=sam))
        return after_click, after_unclick, sam.calls, r.status_line(T)
    after_click, after_unclick, calls, status = arun(go())
    assert after_click == ["member"] and after_unclick == [] and calls == [("add", "member"), ("remove", "member")]
    assert "verified=1" in status and "unverified=1" in status


def test_gate_catches_up_clicks_made_while_off():
    fast()

    async def go():
        new, old, bot = Member(7), Member(8), Member(9, bot=True)
        d, r = make_runner([], conf=GATE)
        g, ch = server(guild={"members": [new, old, bot]})
        old.roles.append(g.get_role(3))                                        # already verified earlier
        msg = await ch["rules"].send(texts.VERIFY_MESSAGE)
        r.state.put("gate_message:80", str(msg.id))
        msg.reactions = [Reaction(CHECK, [bot, new, old, types.SimpleNamespace(id=10, bot=False)]),   # 10 left
                         Reaction("❌", [Member(11)])]
        LOGS.clear()
        await gated(r, g)
        return new.calls, old.calls, bot.calls
    assert arun(go()) == ([("add", "member")], [], [])
    assert any("1 who clicked" in line for line in LOGS), LOGS


def test_gate_off_when_role_name_is_shared():
    fast()

    async def go():
        sam = Member(7)
        d, r = make_runner([], conf=GATE)
        g, ch = server(guild={"members": [sam], "roles": default_roles() + [Role(5, "member", 1)]})
        LOGS.clear()
        b = await gated(r, g)
        await b.on_raw_reaction_add(click(g, 1, 7, member=sam))
        return len(ch["rules"].sent), sam.calls, r.status_line(T)
    sent, calls, status = arun(go())
    assert sent == 0 and calls == [] and "gate=OFF" in status
    assert any("2 roles are named 'member'" in line and "gate is OFF" in line for line in LOGS), LOGS


def test_gate_warns_about_missing_permission():
    fast()

    async def go():
        d, r = make_runner([], conf=GATE)
        g, ch = server(guild={"manage_roles": False})
        LOGS.clear()
        await gated(r, g)
        return len(gate_msgs(ch))
    assert arun(go()) == 1                                                     # still posted: fixing it needs no restart
    assert any("Manage Roles" in line for line in LOGS), LOGS


def test_gate_off_when_it_cannot_post():
    fast()

    async def go():
        d, r = make_runner([], conf=GATE)
        g, ch = server(rules={"send_exc": forbidden()})
        LOGS.clear()
        await gated(r, g)
        return r.status_line(T)
    assert "gate=OFF" in arun(go())
    assert any("#rules" in line and "Send Messages" in line for line in LOGS), LOGS


def test_gate_runs_in_its_real_channel_during_the_dry_run():
    fast()                                                                     # owner, 16 Oct: the ✅ belongs in #verify

    async def go():
        d, r = make_runner([], conf=GATE, test_mode=True)
        g, ch = server()
        await gated(r, g)
        return [m.content for m in ch["rules"].sent], [m.content for m in ch["bot-test"].sent]
    rules_sent, test_sent = arun(go())
    assert rules_sent == [texts.VERIFY_MESSAGE] and texts.VERIFY_MESSAGE not in test_sent


def test_no_gate_without_settings():
    fast()

    async def go():
        d, r = make_runner([])
        g, ch = server()
        b = await gated(r, g)
        await b.on_raw_reaction_add(click(g, 1, 7, member=Member(7)))
        return len(ch["rules"].sent), r.status_line(T)
    sent, status = arun(go())
    assert sent == 0 and "gate=OFF" in status


def test_gate_catches_up_after_reconnect():
    fast()

    async def go():
        sam = Member(7)
        d, r = make_runner([], conf=GATE)
        g, ch = server(guild={"members": [sam]})
        b = await gated(r, g)
        gate_msgs(ch)[0].reactions = [Reaction(CHECK, [sam])]                 # clicked while the PC slept
        await b.on_ready()                                                     # Discord's fresh READY after the gap
        await b.gate_task
        return sam.calls, len(gate_msgs(ch))
    assert arun(go()) == ([("add", "member")], 1)


def test_gate_catch_up_stops_at_first_refusal():
    fast()

    async def go():
        people = [Member(i, exc=forbidden()) for i in (7, 8, 9)]
        d, r = make_runner([], conf=GATE)
        g, ch = server(guild={"members": people})
        msg = await ch["rules"].send(texts.VERIFY_MESSAGE)
        r.state.put("gate_message:80", str(msg.id))
        msg.reactions = [Reaction(CHECK, people)]
        LOGS.clear()
        await gated(r, g)
        return sum(len(p.calls) for p in people)
    assert arun(go()) == 1                                                     # one refused try, not one per person
    assert any("stopped" in line for line in LOGS), LOGS


def test_gate_deleted_role_is_reported():
    fast()

    async def go():
        sam = Member(7, exc=not_found())                                       # Discord: Unknown Role
        d, r = make_runner([], conf=GATE)
        g, ch = server(guild={"members": [sam]})
        b = await gated(r, g)
        await b.on_raw_reaction_add(click(g, gate_msgs(ch)[0].id, 7, member=sam))
        return r.last_error
    assert "verify role" in (arun(go()) or "")


def test_gate_setup_crash_is_logged_and_off():
    fast()

    async def go():
        d, r = make_runner([], conf=GATE)
        r.state.get = lambda key: (_ for _ in ()).throw(RuntimeError("disk"))
        g, ch = server()
        LOGS.clear()
        await gated(r, g)
        return r.status_line(T)
    assert "gate=OFF" in arun(go())
    assert any("disk" in line and "gate is OFF" in line for line in LOGS), LOGS


def test_gate_repairs_itself_while_running():
    fast()

    async def go():
        d, r = make_runner([], conf=GATE)
        g, ch = server()
        b = await gated(r, g)
        first = gate_msgs(ch)[0]
        first.bot_reactions = []                                               # someone removed the bot's ✅
        await b.on_raw_reaction_remove(click(g, first.id, BOT_ID))
        await b.gate_task
        readded = first.bot_reactions == [CHECK]
        first.bot_reactions = []                                               # "Remove All Reactions"
        await b.on_raw_reaction_clear(types.SimpleNamespace(guild_id=g.id, message_id=first.id, channel_id=80))
        await b.gate_task
        recleared = first.bot_reactions == [CHECK]
        first.deleted = True                                                   # the message was deleted
        await b.on_raw_message_delete(types.SimpleNamespace(guild_id=g.id, message_id=first.id, channel_id=80))
        await b.gate_task
        new = gate_msgs(ch)
        sam = Member(7)
        g.members[7] = sam
        await b.on_raw_reaction_add(click(g, new[0].id, 7, member=sam))       # clicks on the new message work
        return readded, recleared, len(new), new[0].id != first.id, sam.calls
    assert arun(go()) == (True, True, 1, True, [("add", "member")])


def test_gate_refuses_powerful_role():
    fast()

    async def go():
        sam = Member(7)
        d, r = make_runner([], conf=GATE)
        roles = [Role(1, "@everyone", 0), Role(2, "Candled BOT", 5), Role(3, "member", 3, manage_messages=True)]
        g, ch = server(guild={"members": [sam], "roles": roles})
        LOGS.clear()
        b = await gated(r, g)
        await b.on_raw_reaction_add(click(g, 1, 7, member=sam))
        return len(ch["rules"].sent), sam.calls
    assert arun(go()) == (0, [])
    assert any("moderator" in line and "gate is OFF" in line for line in LOGS), LOGS


async def until(cond, timeout=3.0):
    """Wait for the bot's background loop instead of betting on one fixed sleep (a busy PC is slower)."""
    for _ in range(int(timeout / 0.02)):
        if cond():
            return
        await asyncio.sleep(0.02)


def test_post_is_tracked_and_its_mc_line_is_edited():
    """Owner, 23 Oct: "instead of it spamming and showing down 50% make it show the mc change beside the original
    post" -- the price round edits the post's first line; nothing new is sent."""
    fast()

    async def go():
        d, r = make_runner([coin(1)], prices=FakePrices(2.5))
        g, ch = server()
        b = await booted(r, g)
        await until(lambda: any(m.embed is not None and m.edits for m in ch["basic"].sent))   # post, then the round
        b.rounds_task.cancel()
        post = next(m for m in ch["basic"].sent if m.embed is not None)
        return post, r.state.all_tracked(), ch["basic"].sent
    post, tracked, sent = arun(go())
    assert len(tracked) == 1 and tracked[0]["message_id"] == str(post.id) and tracked[0]["ref_px"] == 0.001
    assert [m for m in sent if m.embed is not None] == [post] and post.edits == 1   # the post itself changed
    assert not [m for m in sent if m.reference is not None]                   # no replies
    first = post.embed.description.split("\n")[0]
    assert first.startswith("**MC $99.0K → $247.5K (+150%, best 2.5x)** · Liq "), first
    assert post.content == coin(1)["mint"] and [f.name for f in post.embed.fields] == ["Contract address"]
    assert tracked[0]["shown"] == 2.5 and tracked[0]["hit"] == "2"


def test_deleted_post_is_left_alone():
    fast()

    async def go():
        d, r = make_runner([], prices=FakePrices(0.4))
        g, ch = server()
        b = await booted(r, g)
        r.state.add_tracked("424242", "MINTGONE", "10", 1.8e9, 0.001, 30000.0, 5, "OK")   # its post was deleted
        LOGS.clear()
        await b.edit_post("10", "424242", "MC $30.0K → $12.0K (-60%)")
        b.rounds_task.cancel()
        return ch["basic"].sent
    sent = arun(go())
    assert not [m for m in sent if m.embed is not None or m.reference is not None]   # nothing sent in its place
    assert not [x for x in LOGS if "problem" in x], LOGS                      # and no error: a deleted post is normal


class Interaction:
    def __init__(self, channel_id):
        self.channel_id, self.calls = channel_id, []
        outer = self

        class Response:
            async def defer(self, ephemeral=False, thinking=False):
                outer.calls.append(("defer", ephemeral, thinking))

            async def send_message(self, content=None, ephemeral=False):
                outer.calls.append(("message", content, ephemeral))

        class Followup:
            async def send(self, content=None, embed=None, ephemeral=False):
                outer.calls.append(("followup", embed.title, ephemeral) if embed is not None
                                   else ("followup-text", content, ephemeral))
        self.response, self.followup = Response(), Followup()


def test_stats_private_and_deferred():
    fast()

    async def go():
        d, r = make_runner([])
        r.state.add_tracked("m1", "MINT1", "10", T, 1.0, 1e4, 80, "STRONG")
        g, ch = server()
        b = await booted(r, g)
        b.rounds_task.cancel()
        live = Interaction(40)
        await b.answer_stats(live)
        d2, rt = make_runner([], test_mode=True)
        bt = await booted(rt, g)
        bt.rounds_task.cancel()
        wrong, right = Interaction(40), Interaction(50)
        await bt.answer_stats(wrong)
        await bt.answer_stats(right)
        return live.calls, wrong.calls, right.calls
    live, wrong, right = arun(go())
    assert live == [("defer", True, True), ("followup", "Candle bot: the whole record", True)]
    assert wrong[0][0] == "message" and "Test mode" in wrong[0][1] and wrong[0][2] is True
    assert right[-1] == ("followup", "Candle bot: the whole record", True)


def test_stats_counts_only_this_channel_and_never_hangs():
    fast()

    async def go():
        d, r = make_runner([])
        r.state.add_tracked("live", "MINT1", "10", T, 1.0, 1e4, 80, "STRONG")      # #basic = the post channel
        r.state.add_tracked("dry", "MINT2", "50", T, 1.0, 1e4, 80, "STRONG")       # an old dry-run post
        g, ch = server()
        b = await booted(r, g)
        b.rounds_task.cancel()
        seen = []
        real = app.tracking.stats
        app.tracking.stats = lambda rows, now: seen.append([x["message_id"] for x in rows]) or real(rows, now)
        try:
            await b.answer_stats(Interaction(40))
            r.state.all_tracked = lambda: (_ for _ in ()).throw(RuntimeError("disk"))
            broken = Interaction(40)
            await b.answer_stats(broken)
        finally:
            app.tracking.stats = real
        return seen, broken.calls

    seen, broken = arun(go())
    assert seen == [["live"]]
    assert broken[0][0] == "defer" and broken[-1][0] == "followup-text" and "try again" in broken[-1][1]


def test_commands_sync_failure_is_logged():
    fast()

    async def go():
        d, r = make_runner([])
        g, ch = server()
        b = await booted(r, g)
        b.rounds_task.cancel()

        async def refuse(guild=None):
            raise forbidden()
        b.tree.sync = refuse
        LOGS.clear()
        await app.Bot.sync_commands(b)
    arun(go())
    assert any("/stats" in line and "applications.commands" in line for line in LOGS), LOGS


def test_honeypot_kicks_posters_and_warns():
    fast()

    async def go():
        d, r = make_runner([], conf=TRAP, test_mode=True)                      # works in the real channel in the dry run
        g, ch = server()
        b = await booted(r, g)
        b.rounds_task.cancel()
        await b.honeypot_task
        warnings = [m.content for m in ch[POT].sent]
        await booted(r, g)                                                      # a restart doesn't repeat the warning
        spam = Message("free nitro", ch[POT], g, author=Author(uid=66))
        await b.on_message(spam)
        mod = Message("testing", ch[POT], g, author=Author(uid=67, roles=("Mod",)))
        boss = Message("hello", ch[POT], g, author=Author(uid=1))              # the server owner (owner_id=1)
        robot = Message("beep", ch[POT], g, author=Author(uid=68, bot=True))
        elsewhere = Message("hi all", ch["general"], g, author=Author(uid=69))
        for m in (mod, boss, robot, elsewhere):
            await b.on_message(m)
        return warnings, len([m for m in ch[POT].sent if m.content == texts.HONEYPOT_NOTE]), spam.deleted, \
            getattr(g, "kicked", []), (mod.deleted, boss.deleted, robot.deleted, elsewhere.deleted), r.status_line(T)
    warnings, notes, deleted, kicked, spared, status = arun(go())
    assert warnings == [texts.HONEYPOT_NOTE] and notes == 1
    assert deleted and [k[0] for k in kicked] == [66] and "honeypot" in kicked[0][1].lower()
    assert spared == (False, False, False, False) and "kicks=1" in status
    assert any("kicked user 66" in line for line in LOGS)


def test_honeypot_kick_refused_is_logged():
    fast()

    async def go():
        d, r = make_runner([], conf=TRAP)
        g, ch = server()
        g.kick_exc = forbidden()                                               # e.g. their role is above the bot's
        b = await booted(r, g)
        b.rounds_task.cancel()
        spam = Message("hi", ch[POT], g, author=Author(uid=66, roles=("Premium Access",)))
        LOGS.clear()
        await b.on_message(spam)
        return spam.deleted
    assert arun(go()) is True
    assert any("couldn't kick user 66" in line for line in LOGS), LOGS


async def restarted(runner, guild):
    """Start the bot again on the same state.db (what a restart does), with its background loop stopped."""
    b = await booted(runner, guild)
    b.rounds_task.cancel()
    await b.honeypot_task
    return b


def test_renamed_honeypot_still_kicks():
    fast()                                                                     # 16 Oct 21:22: 🍯honeypot -> #mr-beast

    async def go():
        d, r = make_runner([], conf=TRAP)
        g, ch = server()
        await restarted(r, g)                                                  # the name matches: its id is remembered
        ch[POT].name = "mr-beast"                                              # renamed while the bot was off
        LOGS.clear()
        b = await restarted(r, g)
        spam = Message("free nitro", ch[POT], g, author=Author(uid=66))
        await b.on_message(spam)
        return spam.deleted, getattr(g, "kicked", []), [m.content for m in ch[POT].sent]
    deleted, kicked, sent = arun(go())
    assert deleted and [k[0] for k in kicked] == [66] and sent == [texts.HONEYPOT_NOTE]   # same channel: one warning
    assert any(f"#{POT} was renamed to #mr-beast" in line and "still using it" in line and "config.json" in line
               for line in LOGS), LOGS
    assert any("honeypot=renamed" in line for line in LOGS), LOGS


def test_renamed_post_channel_still_gets_posts():
    fast()

    async def go():
        d, r = make_runner([])
        g, ch = server()
        await restarted(r, g)
        ch["basic"].name = "\U0001f5e3️callouts"
        r.tracker.coins = [coin(1)]
        b = await booted(r, g)
        await until(lambda: any(m.embed is not None for m in ch["basic"].sent))
        b.rounds_task.cancel()
        return [m for m in ch["basic"].sent if m.embed is not None], \
            [m for m in ch["basic"].sent if m.content == texts.PIN_BASIC]
    posts, pins = arun(go())
    assert len(posts) == 1 and len(pins) == 1                                  # the pinned note isn't repeated either


def test_renamed_verify_channel_keeps_the_gate():
    fast()

    async def go():
        d, r = make_runner([], conf=GATE)
        g, ch = server()
        await gated(r, g)
        first = gate_msgs(ch)
        ch["rules"].name = "verify"
        LOGS.clear()
        await gated(r, g)
        return first, gate_msgs(ch), r.status_line(T)
    first, again, status = arun(go())
    assert len(first) == 1 and again == first and "gate=on" in status         # same channel, same message, no copy
    assert any("#rules was renamed to #verify" in line and "still using it" in line for line in LOGS), LOGS


def test_deleted_channel_turns_its_feature_off_loudly():
    fast()

    async def go():
        d, r = make_runner([], conf=TRAP)
        g, ch = server()
        await restarted(r, g)
        g.text_channels.remove(ch[POT])                                        # deleted: its remembered id is gone too
        LOGS.clear()
        b = await restarted(r, g)
        spam = Message("free nitro", ch[POT], g, author=Author(uid=66))
        await b.on_message(spam)
        return spam.deleted, getattr(g, "kicked", [])
    assert arun(go()) == (False, [])
    assert any(line.startswith("SETUP PROBLEM") and f"#{POT}" in line and "honeypot" in line and "OFF" in line
               for line in LOGS), LOGS


def test_new_name_in_config_never_falls_back_to_an_old_channel():
    fast()                                                       # config.json changed on purpose: what it says, or nothing

    async def go():
        d, r = make_runner([], conf=TRAP)
        g, ch = server()
        await restarted(r, g)
        r.config = dataclasses.replace(TRAP, honeypot_channel="spam-trap")    # no channel has (or had) this name
        LOGS.clear()
        b = await restarted(r, g)
        spam = Message("free nitro", ch[POT], g, author=Author(uid=66))
        await b.on_message(spam)
        return spam.deleted, r.ids.get("honeypot")
    assert arun(go()) == (False, None)
    assert any(line.startswith("SETUP PROBLEM") and "#spam-trap" in line and "OFF" in line for line in LOGS), LOGS


def test_name_match_wins_over_the_remembered_channel():
    fast()

    async def go():
        d, r = make_runner([], conf=TRAP)
        g, ch = server()
        await restarted(r, g)
        ch[POT].name = "old-pot"
        g.text_channels.append(Chan(91, POT))                                  # a new channel took the name
        await restarted(r, g)
        first = r.ids.get("honeypot")
        g.get_channel(91).name = "new-pot"                                     # ... and is renamed later
        await restarted(r, g)
        return first, r.ids.get("honeypot")
    assert arun(go()) == ("91", "91")                                          # the new one is the one remembered


def test_memory_trouble_never_blocks_the_name_lookup():
    fast()

    async def go():
        d, r = make_runner([], conf=TRAP)
        r.state.put = lambda key, value: (_ for _ in ()).throw(RuntimeError("disk full"))
        g, ch = server()
        LOGS.clear()
        await restarted(r, g)
        return r.ids.get("honeypot")
    assert arun(go()) == "90"
    assert any("couldn't remember" in line and "disk full" in line for line in LOGS), LOGS


def staff():
    """The test server's roles plus the exempt role of CONF / GATE / TRAP ("Mod") and the Premium role."""
    return default_roles() + [Role(6, "Mod", 4), Role(8, "Premium", 6)]


def test_renamed_exempt_role_is_still_exempt():
    fast()                                                       # renaming MODERATOR must not let the bot act on mods

    async def go():
        d, r = make_runner([], conf=TRAP)
        g, ch = server(guild={"roles": staff()})
        await restarted(r, g)                                                  # the name matches: its id is remembered
        mod = g.get_role(6)
        mod.name = "Moderators"                                                # renamed while the bot was off
        LOGS.clear()
        b = await restarted(r, g)
        trapped = Message("testing", ch[POT], g, author=Author(uid=67, roles=(mod,)))
        guarded = Message(f"ape {PUMP}", ch["general"], g, author=Author(uid=67, roles=(mod,)))
        for m in (trapped, guarded):
            await b.on_message(m)
        return trapped.deleted, guarded.deleted, getattr(g, "kicked", [])
    assert arun(go()) == (False, False, [])                                    # not kicked, address not removed
    assert any("role 'Mod' was renamed to 'Moderators'" in line and "still using it" in line and "config.json" in line
               for line in LOGS), LOGS
    assert any("connected" in line and "Mod=renamed" in line for line in LOGS), LOGS


def test_exempt_role_renamed_while_running_stays_exempt():
    fast()

    async def go():
        d, r = make_runner([], conf=TRAP)
        g, ch = server(guild={"roles": staff()})
        b = await restarted(r, g)
        g.get_role(6).name = "Moderators"
        m = Message("testing", ch[POT], g, author=Author(uid=67, roles=(g.get_role(6),)))
        await b.on_message(m)
        return m.deleted, getattr(g, "kicked", [])
    assert arun(go()) == (False, [])


def test_renamed_gate_role_keeps_the_gate():
    fast()                                                       # renaming "member" must not switch the ✅ gate off

    async def go():
        sam = Member(7)
        d, r = make_runner([], conf=GATE)
        g, ch = server(guild={"members": [sam]})
        await gated(r, g)
        g.get_role(3).name = "verified"
        LOGS.clear()
        b = await gated(r, g)
        await b.on_raw_reaction_add(click(g, gate_msgs(ch)[0].id, 7, member=sam))
        return [x.id for x in sam.roles], b.gate is not None, len(gate_msgs(ch))
    assert arun(go()) == ([3], True, 1)                                        # same role, same message, no copy
    assert any("role 'member' was renamed to 'verified'" in line and "still using it" in line for line in LOGS), LOGS


def test_deleted_role_is_a_loud_setup_problem():
    fast()

    async def go():
        d, r = make_runner([], conf=dataclasses.replace(GATE, honeypot_channel=POT))
        g, ch = server(guild={"roles": staff()})
        await gated(r, g)
        g.roles = [x for x in g.roles if x.id not in (3, 6)]                   # "member" and "Mod" deleted
        LOGS.clear()
        b = await gated(r, g)
        await b.honeypot_task
        spam = Message("hi", ch[POT], g, author=Author(uid=67, roles=("Moderators",)))
        await b.on_message(spam)
        return b.gate, spam.deleted
    assert arun(go()) == (None, True)                                          # as before: gate off, mods not exempt
    assert any(line.startswith("SETUP PROBLEM") and "'member'" in line and "gate is OFF" in line for line in LOGS), LOGS
    assert any(line.startswith("SETUP PROBLEM") and "'Mod'" in line and "NOT exempt" in line for line in LOGS), LOGS


def test_new_role_name_in_config_never_falls_back_to_an_old_role():
    fast()                                                       # config.json changed on purpose: what it says, or nothing

    async def go():
        d, r = make_runner([], conf=GATE)
        g, ch = server()
        await gated(r, g)
        r.config = dataclasses.replace(GATE, verify_role="verified")          # no role has (or had) this name
        LOGS.clear()
        return (await gated(r, g)).gate
    assert arun(go()) is None
    assert any(line.startswith("SETUP PROBLEM") and "'verified'" in line and "gate is OFF" in line
               for line in LOGS), LOGS


def test_name_match_wins_over_the_remembered_role():
    fast()

    async def go():
        d, r = make_runner([], conf=GATE)
        g, ch = server()
        await gated(r, g)
        g.get_role(3).name = "old-member"
        g.roles.append(Role(7, "member", 2))                                   # a new role took the name
        first = (await gated(r, g)).gate["role"].id
        g.get_role(7).name = "verified"                                        # ... and is renamed later
        return first, (await gated(r, g)).gate["role"].id
    assert arun(go()) == (7, 7)                                                # the new one is the one remembered


def test_gate_never_gives_premium_even_after_renames():
    fast()                                                       # Premium renamed to the gate's name: refused, by id

    async def go():
        sam = Member(7)
        d, r = make_runner([], conf=GATE)
        g, ch = server(guild={"members": [sam], "roles": staff()})
        await gated(r, g)                                                      # both names match: both ids remembered
        g.get_role(3).name = "old-member"
        g.get_role(8).name = "member"                                          # Premium now carries the gate's name
        LOGS.clear()
        b = await gated(r, g)
        await b.on_raw_reaction_add(click(g, gate_msgs(ch)[0].id, 7, member=sam))
        return b.gate, sam.calls
    assert arun(go()) == (None, [])
    assert any("Premium" in line and "gate is OFF" in line for line in LOGS), LOGS


def test_gate_still_refuses_two_roles_after_a_rename():
    fast()

    async def go():
        d, r = make_runner([], conf=GATE)
        g, ch = server(guild={"roles": default_roles() + [Role(5, "member", 1)]})
        await gated(r, g)                                                      # refused, both ids remembered
        g.get_role(3).name, g.get_role(5).name = "verified", "member-old"
        LOGS.clear()
        b = await gated(r, g)
        return b.gate, len(ch["rules"].sent)
    assert arun(go()) == (None, 0)
    assert any("2 roles were named 'member'" in line and "gate is OFF" in line for line in LOGS), LOGS


def test_role_memory_trouble_never_blocks_the_name_lookup():
    fast()

    async def go():
        d, r = make_runner([], conf=TRAP)
        r.state.put = lambda key, value: (_ for _ in ()).throw(RuntimeError("disk full"))
        g, ch = server(guild={"roles": staff()})
        LOGS.clear()
        b = await restarted(r, g)
        m = Message("testing", ch[POT], g, author=Author(uid=67, roles=(g.get_role(6),)))
        await b.on_message(m)
        return m.deleted
    assert arun(go()) is False                                                 # the name still makes the mod exempt
    assert any("couldn't remember" in line and "'Mod'" in line and "disk full" in line for line in LOGS), LOGS


def test_post_uses_fresh_numbers():
    d, r = make_runner([coin(1)], dex=FreshDex(h1=300.0, mc=99000.0))
    post = r.tick(T)[0]
    lines = post[2]["description"].split("\n")
    assert lines[0].startswith("**MC $99.0K**") and "1h +300%" in post[2]["description"]
    d2, r2 = make_runner([coin(1)], dex=FreshDex(h1=5.0))                    # no longer rising: dropped, not posted
    assert r2.tick(T) == [] and len(r2.queue) == 0
    d3, r3 = make_runner([coin(1)], dex=FreshDex(status="busy"))             # no budget: wait, keep it queued
    assert r3.tick(T) == [] and len(r3.queue) == 1


if __name__ == "__main__": run(globals())
