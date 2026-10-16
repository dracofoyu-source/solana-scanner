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
    return Config(channels={k: raw["channels"][k].strip().lstrip("#") for k in ("basic", "premium", "coin_scan")},
                  premium_role=raw["premium_role"].strip(), exempt_roles=set(raw.get("exempt_roles") or []),
                  guild=(str(raw["guild"]).strip() or None) if raw.get("guild") else None,
                  test_channel=(raw.get("test_channel") or "").strip().lstrip("#") or None,
                  test_guard_channel=(raw.get("test_guard_channel") or "").strip().lstrip("#") or None)


def load_token(bot_dir=BOT_DIR):
    path = Path(bot_dir) / "secrets" / "token.txt"
    token = path.read_text(encoding="utf-8-sig").strip() if path.exists() else ""    # Notepad may add a BOM
    if not token:
        raise ConfigError("Put the bot token in discord_bot/secrets/token.txt")
    return token
