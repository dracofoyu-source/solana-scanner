"""Discord wiring: turns the Runner's decisions into Discord calls. Thin on purpose -- every rule lives in core.py /
handlers.py and is tested there; this layer is tested against a fake Discord (tests/test_discord_events.py).
Watch-only: reads the tracker, posts, replies, removes CA messages in the owner's server; nothing else."""
import asyncio
import concurrent.futures
import os
import time
import traceback
from pathlib import Path

import discord

from discord_bot import texts
from discord_bot.addresses import find_addresses
from discord_bot.config import ConfigError, load_config, load_token
from discord_bot.core import Runner, safe_str
from discord_bot.handlers import Msg
from discord_bot.sources import DexClient, TrackerClient
from discord_bot.state import State

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "discord"
TICK_S, STOP_POLL_S, STATUS_S, PROBLEM_LOG_S = 60, 5, 600, 3600
ORANGE = 0xF7931A


def log(text):
    print(time.strftime("%Y-%m-%d %H:%M:%S ") + text, flush=True)


def to_embed(e):
    emb = discord.Embed(title=e["title"][:256], color=ORANGE)
    for name, value in e["fields"]:
        emb.add_field(name=name, value=str(value)[:1024] or "-", inline=name not in ("Contract address", "Notes"))
    emb.set_footer(text=e["footer"])
    return emb


def to_msg(m, edited=False):
    """A Discord message as the pure decision code sees it; channels by id, so a renamed channel is still the same."""
    ch = m.channel
    parent = getattr(ch, "parent", None)
    author = m.author
    return Msg(channel=str(ch.id), parent_channel=str(parent.id) if parent is not None else None,
               author_id=author.id, author_is_bot=bool(author.bot), is_webhook=m.webhook_id is not None,
               is_system=m.is_system(), is_dm=m.guild is None, role_names={r.name for r in getattr(author, "roles", [])},
               author_is_owner=bool(m.guild and author.id == m.guild.owner_id), text=m.content or "", edited=edited)


class Bot(discord.Client):
    def __init__(self, runner, config):
        intents = discord.Intents.none()
        intents.guilds = intents.guild_messages = intents.message_content = True
        super().__init__(intents=intents)
        self.runner, self.config = runner, config
        self.guild = None
        self.started = False
        self.rounds_task = None
        self.pool = concurrent.futures.ThreadPoolExecutor(1)   # all blocking work, one job at a time
        self.last_problem = 0.0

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
                 "test_guard": self.config.test_guard_channel}
        found = {k: discord.utils.get(self.guild.text_channels, name=n) if n else None for k, n in names.items()}
        for k, n in names.items():
            if n and found[k] is None:
                log(f"setup problem: no channel named #{n} (check the exact name in config.json)")
        ids = {k: str(c.id) if c is not None else None for k, c in found.items()}
        scan_id = ids["test"] if self.runner.test_mode else ids["coin_scan"]
        notice = texts.NOTICE_USE_SCAN.replace("#coin-scan", f"<#{scan_id}>") if scan_id else None
        if not self.runner.configure(ids, notice=notice):
            log("setup problem: the scan channel was not found, so scanning and the CA guard is OFF until it is fixed")
        role_names = {r.name for r in getattr(self.guild, "roles", [])}
        for r in sorted(set(self.config.exempt_roles) - role_names) if role_names else []:
            log(f"setup problem: no role named {r!r} (exempt_roles in config.json) -- its members are NOT exempt")
        log(f"connected to server {self.guild.name!r} as {self.user} (test_mode={self.runner.test_mode}); channels "
            + ", ".join(f"{k}={'ok' if found[k] is not None else 'missing'}" for k, n in names.items() if n))
        self.rounds_task = asyncio.get_running_loop().create_task(self.rounds())
        await self.pin_notes()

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
                for _, channel, embed, mint in await self.blocking(self.runner.tick, now):
                    ch = self.guild.get_channel(int(channel)) if channel else None
                    try:
                        if ch is None:
                            raise RuntimeError(f"no channel {channel}")
                        await ch.send(content=mint, embed=to_embed(embed))   # the address as text: copyable on phones
                        await self.blocking(self.runner.accepted, mint, now)
                        log(f"posted {mint} in #{ch.name}")
                    except Exception as e:             # network trouble or a refusal: try the coin again later
                        await self.blocking(self.runner.rejected, mint, now, e)
                        self.problem("post", e)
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
        msg = to_msg(m, edited)
        actions = await self.blocking(self.runner.decide_message, msg, time.time())
        removed = False
        for a in actions:
            try:
                if a[0] == "reply":
                    mint = dict(a[1]["fields"]).get("Contract address")
                    await m.reply(content=mint, embed=to_embed(a[1]), mention_author=False)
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
        runner = Runner(config, State(DATA / "state.db"), TrackerClient(), DexClient(), test_mode=test_mode)
    except ValueError as e:
        raise ConfigError(str(e)) from None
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
