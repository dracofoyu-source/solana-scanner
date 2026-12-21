"""The bot's settings (discord_bot/config.json, not secret) and its token (discord_bot/secrets/token.txt, secret).
Both files are git-ignored. Errors say in plain words what to fix; the token is never printed."""
import json
from dataclasses import dataclass, field
from pathlib import Path

BOT_DIR = Path(__file__).resolve().parent
REQUIRED = ("channels.basic", "channels.premium", "channels.coin_scan", "premium_role")


class ConfigError(Exception):
    pass


@dataclass
class Config:
    channels: dict
    premium_role: str
    exempt_roles: set = field(default_factory=set)
    guild: str | None = None                  # server name or id; may be left out while the bot is in one server
    test_channel: str | None = None           # dry run: posts and scans happen only here
    test_guard_channel: str | None = None     # dry run: the CA guard acts only here
    verify_channel: str | None = None         # the ✅ gate: where the verify message goes (None = no gate)
    verify_role: str | None = None            # ... and the role a ✅ gives
    honeypot_channel: str | None = None       # posting here gets you kicked (None = no honeypot)


def _verify(raw):
    """The optional "verify": {"channel": ..., "role": ...} section -> (channel, role), or (None, None) if absent."""
    v = raw.get("verify")
    if not v:
        return None, None
    channel = v.get("channel") if isinstance(v, dict) else None
    role = v.get("role") if isinstance(v, dict) else None
    if not (isinstance(channel, str) and channel.strip() and isinstance(role, str) and role.strip()):
        raise ConfigError('discord_bot/config.json: "verify" needs both "channel" and "role" (see discord_bot/README.md)')
    return channel.strip().lstrip("#"), role.strip()


def load_config(bot_dir=BOT_DIR):
    path = Path(bot_dir) / "config.json"
    if not path.exists():
        raise ConfigError("No discord_bot/config.json yet: copy config.example.json to config.json and fill it in "
                          "(see discord_bot/README.md)")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        raise ConfigError(f"discord_bot/config.json is not valid JSON: {e}") from None
    for name in REQUIRED:
        node = raw
        for part in name.split("."):
            node = node.get(part) if isinstance(node, dict) else None
        if not isinstance(node, str) or not node.strip():
            raise ConfigError(f"discord_bot/config.json is missing {name} (see discord_bot/README.md)")
    verify_channel, verify_role = _verify(raw)
    exempt_roles = set(raw.get("exempt_roles") or [])
    if verify_role and (verify_role == raw["premium_role"].strip() or verify_role in exempt_roles):
        raise ConfigError(f'discord_bot/config.json: "verify" role {verify_role!r} is the Premium or an exempt role -- '
                          f"anyone clicking the checkmark would get it; use the ordinary member role")
    return Config(channels={k: raw["channels"][k].strip().lstrip("#") for k in ("basic", "premium", "coin_scan")},
                  premium_role=raw["premium_role"].strip(), exempt_roles=set(raw.get("exempt_roles") or []),
                  guild=(str(raw["guild"]).strip() or None) if raw.get("guild") else None,
                  test_channel=(raw.get("test_channel") or "").strip().lstrip("#") or None,
                  test_guard_channel=(raw.get("test_guard_channel") or "").strip().lstrip("#") or None,
                  verify_channel=verify_channel, verify_role=verify_role,
                  honeypot_channel=(raw.get("honeypot") or "").strip().lstrip("#") or None
                  if isinstance(raw.get("honeypot"), str) else None)


def load_token(bot_dir=BOT_DIR):
    path = Path(bot_dir) / "secrets" / "token.txt"
    token = path.read_text(encoding="utf-8-sig").strip() if path.exists() else ""    # Notepad may add a BOM
    if not token:
        raise ConfigError("Put the bot token in discord_bot/secrets/token.txt")
    return token
