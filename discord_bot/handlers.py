"""What to do with a chat message -- pure decisions, no Discord calls (the app carries them out).

#coin-scan: each coin address (max 3) gets a scan reply, 5 a minute per person. Every other channel: a message with a
KNOWN coin address is removed and a short notice points to #coin-scan. Exempt: the server owner and the admin / mod
roles. Ignored everywhere: direct messages, webhooks, system messages and bots. A thread counts as its parent channel.
"""
from dataclasses import dataclass, field

from discord_bot import texts
from discord_bot.addresses import find_addresses

NOTICE_TTL_S = 10


@dataclass
class Msg:
    channel: str
    parent_channel: str | None
    author_id: int
    author_is_bot: bool
    is_webhook: bool
    is_system: bool
    is_dm: bool
    role_names: set
    author_is_owner: bool
    text: str
    edited: bool = False


@dataclass
class Rules:
    scan_channel: str
    exempt_roles: set = field(default_factory=set)
    bot_channels: set = field(default_factory=set)
    notice: str = texts.NOTICE_USE_SCAN


def honeypot_hit(msg, honeypot_channel, exempt_roles):
    """The honeypot (owner, 16 Oct): ANY message there gets its author kicked -- spam bots post in every channel they
    can see; people are warned by the bot's note. Never the server owner, the exempt roles, bots, webhooks or system
    messages. A thread counts as its parent channel."""
    if not honeypot_channel or msg.is_dm or msg.is_webhook or msg.is_system or msg.author_is_bot:
        return False
    if (msg.parent_channel or msg.channel) != honeypot_channel:
        return False
    return not (msg.author_is_owner or msg.role_names & set(exempt_roles))


def decide(msg, rules, scan, known, user_limit, now, note_limit=None):
    """Actions: ("reply", embed, address) / ("note", text) / ("delete",) / ("notice", text, ttl_s)."""
    if msg.is_dm or msg.is_webhook or msg.is_system or msg.author_is_bot:
        return []
    addrs = find_addresses(msg.text)
    if not addrs:
        return []
    channel = msg.parent_channel or msg.channel
    if channel == rules.scan_channel:
        if msg.edited:
            return []
        out = []
        for a in addrs:
            if not user_limit.allow(msg.author_id, now):
                if note_limit is None or note_limit.allow(msg.author_id, now):   # one polite note per minute
                    out.append(("note", texts.NOTE_SCAN_LIMIT))
                break
            out.append(("reply", scan(a), a))
        return out
    if msg.author_is_owner or msg.role_names & rules.exempt_roles:
        return []
    if any(known(a) for a in addrs):
        return [("delete",), ("notice", rules.notice, NOTICE_TTL_S)]
    return []
