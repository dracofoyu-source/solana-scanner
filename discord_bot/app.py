"""Discord wiring: turns the Runner's decisions into Discord calls. Thin on purpose -- every rule lives in core.py /
handlers.py and is tested there. Watch-only: reads the tracker, posts, replies, removes CA messages; nothing else."""
import asyncio
import os
import time
from pathlib import Path

import discord

from discord_bot import texts
from discord_bot.config import load_config, load_token
from discord_bot.core import Runner
from discord_bot.handlers import Msg
from discord_bot.sources import DexClient, TrackerClient
from discord_bot.state import State

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "discord"
TICK_S, STATUS_S, PERM_LOG_S = 60, 600, 3600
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
    ch = m.channel
    parent = getattr(ch, "parent", None)
    author = m.author
    return Msg(channel=getattr(ch, "name", "") or "", parent_channel=getattr(parent, "name", None),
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
        self.last_perm_log = 0.0

    def channel_named(self, name):
        return discord.utils.get(self.guild.text_channels, name=name) if self.guild and name else None

    async def on_ready(self):
        guilds = self.guilds
        want = self.config.guild
        self.guild = next((g for g in guilds if want in (g.name, str(g.id))), None) if want else \
            (guilds[0] if len(guilds) == 1 else None)
        if self.guild is None:
            log(f"setup problem: can't tell which server to use (in {len(guilds)} servers) -- set \"guild\" in config.json")
            return
        log(f"connected to server {self.guild.name!r} as {self.user} (test_mode={self.runner.test_mode})")
        await self.pin_notes()
        self.loop.create_task(self.rounds())

    async def pin_notes(self):
        pins = [(self.config.channels["basic"], texts.PIN_BASIC), (self.config.channels["premium"], texts.PIN_PREMIUM)]
        if self.runner.test_mode:
            pins = [(self.config.test_channel, texts.PIN_BASIC)]
        for name, text in pins:
            ch = self.channel_named(name)
            if ch is None:
                log(f"setup problem: no channel #{name}")
                continue
            try:
                if not any(p.content == text for p in await ch.pins()):
                    await (await ch.send(text)).pin()
            except discord.HTTPException as e:
                self.permission_problem(f"pin in #{name}", e)

    def permission_problem(self, what, e):
        now = time.time()
        if now - self.last_perm_log >= PERM_LOG_S:
            log(f"permission problem ({what}): {type(e).__name__}: {str(e)[:150]}")
            self.last_perm_log = now
        self.runner.last_error = f"{what}: {type(e).__name__}"

    async def rounds(self):
        last_status = 0.0
        while not self.is_closed():
            now = time.time()
            if (DATA / "STOP").exists():
                log("STOP file found: closing")
                await self.close()
                return
            for _, channel, embed, mint in await asyncio.to_thread(self.runner.tick, now):
                ch = self.channel_named(channel)
                try:
                    if ch is None:
                        raise RuntimeError(f"no channel #{channel}")
                    await ch.send(embed=to_embed(embed))
                    self.runner.accepted(mint, now)
                    log(f"posted {mint} in #{channel}")
                except (discord.HTTPException, RuntimeError) as e:
                    self.runner.rejected(mint, now, e)
                    self.permission_problem(f"post in #{channel}", e)
            if now - last_status >= STATUS_S:
                log(self.runner.status_line(now))
                last_status = now
            for _ in range(TICK_S // 5):                 # look for the STOP file every 5 s, so stopping is quick
                if (DATA / "STOP").exists():
                    break
                await asyncio.sleep(5)

    async def handle(self, m, edited):
        if m.author == self.user:
            return
        msg = to_msg(m, edited)
        actions = await asyncio.to_thread(self.runner.decide_message, msg, time.time())
        for a in actions:
            try:
                if a[0] == "reply":
                    await m.reply(embed=to_embed(a[1]), mention_author=False)
                elif a[0] == "note":
                    await m.reply(a[1], mention_author=False, delete_after=10)
                elif a[0] == "delete":
                    await m.delete()
                    log(f"removed a CA message by user {m.author.id} in #{msg.parent_channel or msg.channel}")
                elif a[0] == "notice":
                    await m.channel.send(a[1], delete_after=a[2])
            except discord.HTTPException as e:
                self.permission_problem(f"{a[0]} in #{msg.channel}", e)

    async def on_message(self, m):
        await self.handle(m, edited=False)

    async def on_message_edit(self, before, after):
        if before.content != after.content:
            await self.handle(after, edited=True)


def main(test_mode=False):
    config, token = load_config(), load_token()
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "bot.pid").write_text(str(os.getpid()))
    runner = Runner(config, State(DATA / "state.db"), TrackerClient(), DexClient(), test_mode=test_mode)
    try:
        Bot(runner, config).run(token, log_handler=None)
    finally:
        (DATA / "bot.pid").unlink(missing_ok=True)
