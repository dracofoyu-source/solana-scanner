"""Discord wiring: turns the Runner's decisions into Discord calls. Thin on purpose -- every rule lives in core.py /
handlers.py / verify.py and is tested there; this layer is tested against a fake Discord (tests/test_discord_events.py).
Watch-only: reads the tracker, posts, replies, removes CA messages and gives / takes the ✅ gate's role in the owner's
server; nothing else."""
import asyncio
import concurrent.futures
import os
import time
import traceback
from pathlib import Path

import discord
from discord import app_commands

from discord_bot import older, texts, tracking, verify
from discord_bot.addresses import find_addresses
from discord_bot.bundles import BundleClient
from discord_bot.config import ConfigError, load_config, load_token
from discord_bot.core import Runner, safe_str
from discord_bot.handlers import Msg
from discord_bot.safety import SafetyClient
from discord_bot.sources import DexClient, PriceClient, TrackerClient
from discord_bot.state import State
from discord_bot.trackerdb import TrackerDB

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "discord"
TICK_S, STOP_POLL_S, STATUS_S, PROBLEM_LOG_S = 60, 5, 600, 3600
ORANGE = 0xF7931A
# each channel the bot looks up at start: its setting in config.json, and what is off without it (for the log)
CHANNELS = {"basic": ("channels.basic", "the Running-now posts (live) are"),
            "premium": ("channels.premium", "the #premium pinned note is"),
            "coin_scan": ("channels.coin_scan", "coin scans and the CA guard (live) are"),
            "test": ("test_channel", "the dry run's posts and scans are"),
            "test_guard": ("test_guard_channel", "the dry run's CA guard is"),
            "honeypot": ("honeypot", "the honeypot (spam-bot kicks) is"),
            "verify": ("verify.channel", "the ✅ gate is")}
# each role the bot looks up at start: its setting in config.json, and what goes wrong without it (for the log)
ROLES = {"premium": ("premium_role", "the ✅ gate's never-give-Premium check works by name only"),
         "exempt": ("exempt_roles", "its members are NOT exempt (the honeypot can kick them, the CA guard removes "
                                    "their coin addresses)"),
         "verify": ("verify.role", "the ✅ gate is OFF")}


def log(text):
    print(time.strftime("%Y-%m-%d %H:%M:%S ") + text, flush=True)


def to_embed(e):
    emb = discord.Embed(title=e["title"][:256], description=(e.get("description") or None),
                        color=e.get("color") or ORANGE)
    for name, value in e["fields"]:
        emb.add_field(name=name, value=str(value)[:1024] or "-", inline=False)   # multi-line parts: one per row
    emb.set_footer(text=e["footer"])
    return emb


def to_msg(m, edited=False, exempt=None):
    """A Discord message as the pure decision code sees it; channels by id, so a renamed channel is still the same.
    `exempt`: role id -> its name in config.json's exempt_roles; such a role also counts under that name, so a renamed
    MODERATOR is still exempt."""
    ch = m.channel
    parent = getattr(ch, "parent", None)
    author = m.author
    roles = getattr(author, "roles", [])
    names = {r.name for r in roles} | {exempt[r.id] for r in roles if getattr(r, "id", None) in (exempt or {})}
    return Msg(channel=str(ch.id), parent_channel=str(parent.id) if parent is not None else None,
               author_id=author.id, author_is_bot=bool(author.bot), is_webhook=m.webhook_id is not None,
               is_system=m.is_system(), is_dm=m.guild is None, role_names=names,
               author_is_owner=bool(m.guild and author.id == m.guild.owner_id), text=m.content or "", edited=edited)


class Bot(discord.Client):
    def __init__(self, runner, config):
        intents = discord.Intents.none()
        intents.guilds = intents.guild_messages = intents.message_content = True
        intents.guild_reactions = True                 # the ✅ gate (not a privileged intent)
        super().__init__(intents=intents)
        self.runner, self.config = runner, config
        self.guild = None
        self.started = False
        self.rounds_task = None
        self.gate_task = None
        self.honeypot_task = None
        self.gate = None                               # {"message_id", "role"} once the ✅ gate is on
        self.exempt = {}                               # role id -> its exempt_roles name, found at start
        self.protected_roles = set()                   # ids of the Premium and exempt roles: never given by the gate
        self.pool = concurrent.futures.ThreadPoolExecutor(1)   # all blocking work, one job at a time
        self.last_problem = 0.0
        self.commands_task = None
        self.tree = app_commands.CommandTree(self)

        async def stats(interaction: discord.Interaction):
            await self.answer_stats(interaction)
        self.tree.add_command(app_commands.Command(name="stats", callback=stats,
                                                   description="The bot's whole record, losses included"))

    async def blocking(self, fn, *args):
        return await asyncio.get_running_loop().run_in_executor(self.pool, fn, *args)

    def problem(self, what, e):
        self.runner.last_error = f"{what}: {type(e).__name__}"
        now = time.time()
        if now - self.last_problem >= PROBLEM_LOG_S:
            log(f"problem ({what}): {safe_str(e, 200)}")
            self.last_problem = now

    async def on_error(self, event_method, *args, **kwargs):
        log(f"error in {event_method}: {traceback.format_exc()[-1500:]}")

    async def on_ready(self):
        if self.started:                               # discord.py fires on_ready again after a failed resume
            log("reconnected to Discord")
            self.kick_gate("while the bot was disconnected")   # clicks made during the gap
            return
        self.started = True
        want, guilds = self.config.guild, self.guilds
        self.guild = next((g for g in guilds if want in (g.name, str(g.id))), None) if want else \
            (guilds[0] if len(guilds) == 1 else None)
        if self.guild is None:
            log(f"setup problem: can't tell which server to use (in {len(guilds)} servers) -- set \"guild\" in config.json")
            return
        names = {"basic": self.config.channels["basic"], "premium": self.config.channels["premium"],
                 "coin_scan": self.config.channels["coin_scan"], "test": self.config.test_channel,
                 "test_guard": self.config.test_guard_channel, "honeypot": self.config.honeypot_channel}
        found, how = {}, {}
        for k, n in names.items():
            found[k], how[k] = await self.find_channel(k, n) if n else (None, None)
        # the roles before configure(): until then no rule acts on a message, so a renamed mod is never mistaken
        premium, role_how = await self.find_roles("premium", self.config.premium_role)
        role_how = {"premium": role_how}
        for name in sorted(self.config.exempt_roles):
            exempt, role_how[name] = await self.find_roles("exempt", name)
            self.exempt.update({r.id: name for r in exempt})
        self.protected_roles = {r.id for r in premium} | set(self.exempt)
        ids = {k: str(c.id) if c is not None else None for k, c in found.items()}
        scan_id = ids["test"] if self.runner.test_mode else ids["coin_scan"]
        notice = texts.NOTICE_USE_SCAN.replace("#coin-scan", f"<#{scan_id}>") if scan_id else None
        if not self.runner.configure(ids, notice=notice):
            log("setup problem: the scan channel was not found, so scanning and the CA guard is OFF until it is fixed")
        log(f"connected to server {self.guild.name!r} as {self.user} (test_mode={self.runner.test_mode}); channels "
            + ", ".join(f"{k}={how[k]}" for k, n in names.items() if n)
            + "; roles " + ", ".join(f"{k}={v}" for k, v in role_how.items()))
        self.rounds_task = asyncio.get_running_loop().create_task(self.rounds())
        self.gate_task = asyncio.get_running_loop().create_task(self.setup_gate())
        self.commands_task = asyncio.get_running_loop().create_task(self.sync_commands())
        self.honeypot_task = asyncio.get_running_loop().create_task(self.honeypot_note())
        await self.pin_notes()

    async def find_channel(self, key, name):
        """The text channel config.json calls `name`, and how it was found: "ok" by that name; "renamed" by the id
        remembered the last time the name matched (Discord ids never change); "missing" if neither works -- then what
        needs it is OFF. A name match always wins and is remembered (state.db, "channel:<name>"); a name config.json
        never matched before gets no stand-in."""
        setting, what = CHANNELS[key]
        chans = self.guild.text_channels
        ch = discord.utils.get(chans, name=name)
        try:
            mid = await self.blocking(self.runner.state.get, f"channel:{name}")
            if ch is not None and mid != str(ch.id):
                await self.blocking(self.runner.state.put, f"channel:{name}", str(ch.id))
        except Exception as e:                          # the name lookup still works, as before this memory existed
            log(f"problem: couldn't remember the id of #{name} ({safe_str(e)}) -- if it is renamed, the bot won't "
                f"find it at the next start")
            mid = None
        if ch is not None:
            return ch, "ok"
        old = next((c for c in chans if str(c.id) == mid), None) if mid else None
        if old is not None:
            log(f"#{name} was renamed to #{old.name} -- still using it; update \"{setting}\" in config.json to "
                f"\"{old.name}\"")
            return old, "renamed"
        log(f"SETUP PROBLEM: no channel named #{name} (\"{setting}\" in config.json), and none that had that name "
            f"before is left -- {what} OFF until config.json has the channel's exact current name")
        return None, "missing"

    async def find_roles(self, key, name):
        """The roles config.json calls `name` (normally one), and how they were found -- like find_channel: "ok" by
        that name; "renamed" by the ids remembered the last time the name matched (Discord ids never change);
        "missing" if neither works, with a SETUP PROBLEM line saying what that breaks. A name match always wins and is
        remembered (state.db, "role:<name>"); a name config.json never matched before gets no stand-in."""
        setting, what = ROLES[key]
        roles = list(getattr(self.guild, "roles", None) or [])
        same = [r for r in roles if r.name == name]
        ids = ",".join(sorted(str(r.id) for r in same))
        try:
            mids = await self.blocking(self.runner.state.get, f"role:{name}")
            if same and mids != ids:
                await self.blocking(self.runner.state.put, f"role:{name}", ids)
        except Exception as e:                          # the name lookup still works, as before this memory existed
            log(f"problem: couldn't remember the id of role {name!r} ({safe_str(e)}) -- if it is renamed, the bot "
                f"won't find it at the next start")
            mids = None
        if same:
            return same, "ok"
        had = set((mids or "").split(","))
        old = [r for r in roles if str(r.id) in had]
        if old:
            log(f"role {name!r} was renamed to {', '.join(repr(r.name) for r in old)} -- still using it; in "
                f"config.json change \"{name}\" to \"{old[0].name}\" (\"{setting}\")")
            return old, "renamed"
        log(f"SETUP PROBLEM: no role named {name!r} (\"{setting}\" in config.json), and none that had that name "
            f"before is left -- {what} until config.json has the role's exact current name")
        return [], "missing"

    async def sync_commands(self):
        """Register /stats in the owner's server (instant there; a global command can take an hour to appear)."""
        try:
            where = discord.Object(id=self.guild.id)
            self.tree.copy_global_to(guild=where)
            await self.tree.sync(guild=where)
            log("/stats command ready")
        except Exception as e:
            log(f"setup problem: couldn't add the /stats command ({safe_str(e)}) -- re-invite the bot with the "
                f"applications.commands scope (discord_bot/README.md)")

    async def answer_stats(self, interaction):
        """/stats: the whole record, privately to the asker. Deferred first: Discord allows only 3 s to answer and
        the bot's worker may be busy with a post."""
        deferred = False
        try:
            if self.runner.test_mode and str(interaction.channel_id) != str(self.runner.ids.get("test")):
                await interaction.response.send_message("Test mode: try /stats in the test channel.", ephemeral=True)
                return
            await interaction.response.defer(ephemeral=True, thinking=True)
            deferred = True
            rows = await self.blocking(self.runner.record)
            card = texts.stats_card(tracking.stats(rows, time.time()))
            await interaction.followup.send(embed=to_embed(card), ephemeral=True)
        except Exception as e:
            self.problem("/stats", e)
            if deferred:                                # never leave the asker on "thinking..."
                try:
                    await interaction.followup.send("Couldn't load the record right now -- try again in a minute.",
                                                    ephemeral=True)
                except Exception:
                    pass

    async def edit_post(self, channel, message_id, line):
        """The tracking result on the post itself (owner, 23 Oct: no reply spam): the card's first-line market cap
        becomes `line` ("MC $33.0K → $16.5K (-50%)"); the address text, the rest of the card and the box stay. A
        deleted post has nothing to edit."""
        ch = self.guild.get_channel(int(channel)) if channel else None
        if ch is None:
            return
        try:
            msg = await ch.fetch_message(int(message_id))
            if not msg.embeds:
                return
            emb = msg.embeds[0]
            emb.description = texts.with_mc_line(emb.description, line)
            await msg.edit(embed=emb)
        except discord.NotFound:
            return
        except Exception as e:
            self.problem("post edit", e)

    async def honeypot_note(self):
        """One warning in the honeypot so people don't post there by mistake (remembered; posted again if deleted)."""
        cid = self.runner.ids.get("honeypot")
        ch = self.guild.get_channel(int(cid)) if cid else None
        if ch is None:
            return
        key = f"honeypot_note:{ch.id}"
        try:
            mid = await self.blocking(self.runner.state.get, key)
            if mid:
                try:
                    await ch.fetch_message(int(mid))
                    log(f"honeypot on in #{ch.name}")
                    return
                except discord.NotFound:
                    pass
            note = await ch.send(texts.HONEYPOT_NOTE)
            await self.blocking(self.runner.state.put, key, str(note.id))
            log(f"honeypot on in #{ch.name} (warning posted)")
        except Exception as e:
            log(f"setup problem: couldn't post the honeypot warning in #{ch.name} ({safe_str(e)}) -- the kick still "
                f"works")

    async def trap(self, m):
        """Someone posted in the honeypot: remove the message, then kick them (they can rejoin with an invite)."""
        try:
            await m.delete()
        except Exception as e:
            self.problem("honeypot delete", e)
        try:
            await self.guild.kick(m.author, reason="Posted in the honeypot channel (spam trap)")
        except Exception as e:                          # e.g. their role sits above the bot's in the role list
            log(f"honeypot: couldn't kick user {m.author.id} ({safe_str(e)}) -- their role may be above the bot's")
            return
        self.runner.kicked()
        log(f"honeypot: kicked user {m.author.id}")

    async def setup_gate(self):
        """The ✅ gate, at start: find its channel and role, make sure the verify message (with the bot's own ✅ under
        it) exists, then give the role to everyone who clicked ✅ while the bot was off. The gate stays OFF when there
        is nothing safe to act on: no channel, no single ordinary role of that name, or no verify message."""
        try:
            await self._setup_gate()
        except Exception as e:                          # never let a surprise switch the gate off silently
            self.gate, self.runner.gate_on = None, False
            log(f"setup problem: the ✅ gate couldn't start ({safe_str(e, 200)}) -- the ✅ gate is OFF")

    async def _setup_gate(self):
        c = self.config
        if not (c.verify_channel and c.verify_role):
            return
        # also in the dry run (owner, 16 Oct): the gate only gives a role, nothing else
        ch, _ = await self.find_channel("verify", c.verify_channel)
        if ch is None:
            return
        found, how = await self.find_roles("verify", c.verify_role)
        if not found:
            return                                      # find_roles logged the SETUP PROBLEM
        roles = [verify.RoleInfo(r.id, r.name, r.position,
                                 any(getattr(r.permissions, p, False) for p in verify.POWERFUL))
                 for r in self.guild.roles]
        info, problem = verify.pick_role(roles, c.verify_role, None if how == "ok" else {r.id for r in found})
        problem = problem or verify.unsafe_role(info, self.protected_roles)
        if problem:
            log(f"setup problem: {problem} -- the ✅ gate is OFF")
            return
        me = self.guild.me
        problem = verify.permission_problem(info, me.top_role.position, me.guild_permissions.manage_roles)
        if problem:                                     # fixable in Discord without a restart, so the gate stays on
            log(f"setup problem: {problem} -- until then clicking ✅ gives nothing")
        role = self.guild.get_role(info.id)
        msg = await self.gate_message(ch)
        if msg is None:
            log("the ✅ gate is OFF (no verify message)")
            return
        self.gate = {"message_id": msg.id, "role": role, "channel": ch}
        self.runner.gate_on = True
        log(f"✅ gate on in #{ch.name}: a ✅ gives {role.name!r}")
        await self.catch_up(msg, "while the bot was off")

    def kick_gate(self, why):
        """Check the verify message again (post it again, put the ✅ back) and catch up on clicks: after a reconnect,
        or when someone deleted the message or cleared its reactions. One check at a time."""
        if self.gate is None or (self.gate_task is not None and not self.gate_task.done()):
            return
        self.gate_task = asyncio.get_running_loop().create_task(self.refresh_gate(why))

    async def refresh_gate(self, why):
        try:
            msg = await self.gate_message(self.gate["channel"])
            if msg is not None:
                self.gate["message_id"] = msg.id
                await self.catch_up(msg, why)
        except Exception as e:
            self.problem("verify refresh", e)

    async def catch_up(self, msg, why):
        """Give the role to everyone whose ✅ is on the message (reactions stay while the bot is away). Adds only."""
        given = 0
        try:
            for reaction in getattr(msg, "reactions", None) or []:
                if str(reaction.emoji) != verify.EMOJI:
                    continue
                async for user in reaction.users():
                    if user.bot:
                        continue
                    changed = await self.set_role(user.id, True)
                    if changed is None:                 # refused: every further try would be refused too
                        log(f"✅ catch-up stopped: Discord refused to give {self.gate['role'].name!r} (Manage Roles / "
                            f"the bot's role order); gave it to {given} first -- it runs again at the next start")
                        return
                    given += changed
        except Exception as e:
            self.problem("verify catch-up", e)
        log(f"✅ gate: gave {self.gate['role'].name!r} to {given} who clicked {why}")

    async def gate_message(self, ch):
        """The verify message in `ch`: the one remembered from before, else a new one. None if it can't be posted."""
        key = f"gate_message:{ch.id}"
        mid = await self.blocking(self.runner.state.get, key)
        msg, posted = None, False
        if mid:
            try:
                msg = await ch.fetch_message(int(mid))
            except discord.NotFound:
                msg = None                              # deleted: post a new one
            except Exception as e:                      # can't read it now: don't post a second copy
                log(f"problem: can't read the verify message in #{ch.name} ({safe_str(e)})")
                return None
        try:
            if msg is None:
                msg, posted = await ch.send(texts.VERIFY_MESSAGE), True
            elif msg.content != texts.VERIFY_MESSAGE:
                await msg.edit(content=texts.VERIFY_MESSAGE)
        except Exception as e:
            log(f"setup problem: can't post the verify message in #{ch.name} ({safe_str(e)}) -- let the bot Send "
                f"Messages there")
            return None
        if posted:
            try:
                await self.blocking(self.runner.state.put, key, str(msg.id))
            except Exception as e:
                log(f"problem: couldn't remember the verify message ({safe_str(e)}) -- a second copy may be posted "
                    f"at the next start")
        try:
            await msg.add_reaction(verify.EMOJI)         # the bot needs Add Reactions here; members then click its ✅
        except Exception as e:
            log(f"setup problem: can't add the ✅ under the verify message ({safe_str(e)}) -- let the bot Add "
                f"Reactions in #{ch.name}")
        return msg

    async def set_role(self, user_id, give, member=None):
        """Give or take the gate's role. True if it changed; False if there was nothing to do, the person left the
        server or the role is gone; None if Discord refused (Manage Roles / role order) -- the reason is in last_error."""
        role = self.gate["role"]
        try:
            if member is None:
                try:
                    member = await self.guild.fetch_member(user_id)
                except discord.NotFound:
                    return False                        # left the server
            if member.bot:
                return False
            has = any(r.id == role.id for r in member.roles)
            if give and not has:
                await member.add_roles(role, reason="clicked ✅ on the verify message")
            elif not give and has:
                await member.remove_roles(role, reason="removed their ✅ from the verify message")
            else:
                return False
        except discord.Forbidden as e:
            self.problem("verify role", e)
            return None
        except Exception as e:                          # e.g. the role was deleted after start (Unknown Role)
            self.problem("verify role", e)
            return False
        self.runner.role_changed(give)
        log(f"{'gave' if give else 'took'} {role.name!r} {'to' if give else 'from'} user {user_id}")
        return True

    def is_gate_message(self, p):
        return (self.gate is not None and self.guild is not None and p.guild_id == self.guild.id
                and str(p.message_id) == str(self.gate["message_id"]))

    async def on_reaction(self, p, added):
        if self.gate is None or self.guild is None or p.guild_id != self.guild.id:
            return
        bot_id = getattr(self.user, "id", None)
        if not added and p.user_id == bot_id and self.is_gate_message(p):
            self.kick_gate("after the bot's ✅ was removed")          # members can only click a ✅ that is there
            return
        member = getattr(p, "member", None) if added else None       # Discord sends no member when a ✅ is removed
        act = verify.reaction_action(p.message_id, str(p.emoji), p.user_id, bool(member and member.bot), added,
                                     self.gate["message_id"], bot_id)
        if act:
            await self.set_role(p.user_id, act == "add", member=member)

    async def on_raw_reaction_add(self, payload):
        await self.on_reaction(payload, added=True)

    async def on_raw_reaction_remove(self, payload):
        await self.on_reaction(payload, added=False)

    async def on_raw_reaction_clear(self, payload):
        if self.is_gate_message(payload):
            self.kick_gate("after its reactions were cleared")

    async def on_raw_reaction_clear_emoji(self, payload):
        if self.is_gate_message(payload) and str(payload.emoji) == verify.EMOJI:
            self.kick_gate("after its ✅ reactions were cleared")

    async def on_raw_message_delete(self, payload):
        if self.is_gate_message(payload):
            self.kick_gate("after the verify message was deleted")

    async def pin_notes(self):
        keys = [("test", texts.PIN_BASIC)] if self.runner.test_mode else \
            [("basic", texts.PIN_BASIC), ("premium", texts.PIN_PREMIUM)]
        for key, text in keys:
            cid = self.runner.ids.get(key)
            ch = self.guild.get_channel(int(cid)) if cid else None
            if ch is None:
                continue
            sent = None
            try:
                if any(p.content == text for p in [p async for p in ch.pins()]):
                    continue
                sent = await ch.send(text)
                await sent.pin()
            except Exception as e:                     # usually a missing "Pin Messages" permission
                self.problem(f"pin in #{ch.name}", e)
                if sent is not None:
                    try:
                        await sent.delete()            # don't leave an unpinned copy that would repeat at every start
                    except Exception:
                        pass

    async def rounds(self):
        last_status = 0.0
        while not self.is_closed():
            now = time.time()
            if (DATA / "STOP").exists():
                log("STOP file found: closing")
                await self.close()
                return
            try:
                for kind, channel, embed, mint, meta in await self.blocking(self.runner.tick, now):
                    if kind in ("skip", "watch"):      # left out (bundles / crowded), or a watch-only note: one log line
                        log(meta["log"])
                        continue
                    ch = self.guild.get_channel(int(channel)) if channel else None
                    try:
                        if ch is None:
                            raise RuntimeError(f"no channel {channel}")
                        sent = await ch.send(mint, embed=to_embed(embed))   # bare address as text: phones can't copy from a card
                    except Exception as e:             # network trouble or a refusal: try the coin again later
                        await self.blocking(self.runner.rejected, mint, now, e)
                        self.problem("post", e)
                        continue
                    await self.blocking(self.runner.accepted, mint, now, ch.id, sent.id, meta)
                    log(f"posted {mint} in #{ch.name} ({meta.get('band')}"
                        f"{'' if meta.get('score') is None else ' ' + str(meta.get('score'))})")
                for channel, message_id, line in await self.blocking(self.runner.track, now):
                    await self.edit_post(channel, message_id, line)
            except Exception as e:                     # a bug in one round must never stop the bot
                self.runner.last_error = f"round: {type(e).__name__}"
                log(f"round error {safe_str(e, 200)}")
            if now - last_status >= STATUS_S:
                log(self.runner.status_line(now))
                last_status = now
            for _ in range(max(1, int(TICK_S / STOP_POLL_S))):   # look for the STOP file every few seconds
                if (DATA / "STOP").exists():
                    break
                await asyncio.sleep(STOP_POLL_S)

    async def handle(self, m, edited):
        if self.guild is None or m.guild is None or m.guild.id != self.guild.id:
            return                                     # only the owner's server (direct messages are ignored too)
        if m.author == self.user:
            return
        msg = to_msg(m, edited, self.exempt)
        if self.runner.honeypot_hit(msg):              # before anything else: the trap wins
            await self.trap(m)
            return
        actions = await self.blocking(self.runner.decide_message, msg, time.time())
        removed = False
        for a in actions:
            try:
                if a[0] == "reply":
                    await m.reply(a[2], embed=to_embed(a[1]), mention_author=False)   # bare address: Copy Text on a phone
                elif a[0] == "note":
                    await m.reply(a[1], mention_author=False, delete_after=10)
                elif a[0] == "delete":
                    await m.delete()
                    removed = True
                    self.runner.removed()
                    log(f"removed a message by user {m.author.id} in channel {msg.parent_channel or msg.channel}: "
                        f"{' '.join(find_addresses(m.content))}")
                elif a[0] == "notice" and removed:      # no notice if the message couldn't be removed
                    await m.channel.send(a[1], delete_after=a[2])
            except Exception as e:
                self.problem(f"{a[0]} in channel {msg.channel}", e)

    async def on_message(self, m):
        await self.handle(m, edited=False)

    async def on_raw_message_edit(self, payload):
        """Every edit, also of messages older than the bot's cache (on_message_edit would miss those)."""
        m, cached = payload.message, payload.cached_message
        if cached is not None and cached.content == m.content:
            return                                     # e.g. a link preview was added: the text didn't change
        await self.handle(m, edited=True)


def main(test_mode=False):
    config, token = load_config(), load_token()
    DATA.mkdir(parents=True, exist_ok=True)
    try:
        state, trackerdb = State(DATA / "state.db"), TrackerDB()
        runner = Runner(config, state, TrackerClient(), DexClient(), test_mode=test_mode,
                        safety=SafetyClient(), trackerdb=trackerdb, prices=PriceClient(),
                        bundles=BundleClient(trackerdb, state), tuned_path=DATA / "tuned.json")
    except ValueError as e:
        raise ConfigError(str(e)) from None
    if not test_mode:               # the dry run shares data/discord: one shadow per data folder (review)
        older.start(DATA, log)      # shadow only: its own thread, never posts (research/callouts/older_coins/DESIGN.md)
    pid = DATA / "bot.pid"
    pid.write_text(str(os.getpid()))
    try:
        Bot(runner, config).run(token, log_handler=None)
    except discord.LoginFailure:
        raise ConfigError("Discord refused the bot token in discord_bot/secrets/token.txt -- copy it again "
                          "(discord_bot/README.md step 1)") from None
    except discord.PrivilegedIntentsRequired:
        raise ConfigError("switch ON 'Message Content Intent' for the bot (discord_bot/README.md step 1), then start "
                          "again") from None
    finally:
        pid.unlink(missing_ok=True)
