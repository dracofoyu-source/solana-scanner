"""python -m discord_bot [--check] [--test-channel]"""
import argparse
import sys

from discord_bot.config import BOT_DIR, ConfigError, load_config, load_token
from discord_bot.sources import TrackerClient


def utf8_output(*streams):
    """Channel names carry emojis. Started hidden on Windows, Python writes its log in the old Windows code page,
    which can't hold them, and the first such line would crash the bot -- so write UTF-8 instead."""
    for s in streams or (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="backslashreplace")


def check(bot_dir):
    ok = True
    try:
        c = load_config(bot_dir)
        print(f"[ok]   config.json: channels #{c.channels['basic']} #{c.channels['premium']} #{c.channels['coin_scan']}, "
              f"role {c.premium_role!r}, exempt {sorted(c.exempt_roles)}")
    except ConfigError as e:
        ok = False
        print(f"[todo] config.json: {e}")
    try:
        load_token(bot_dir)
        print("[ok]   token file present (not shown)")
    except ConfigError as e:
        ok = False
        print(f"[todo] token: {e}")
    try:
        import discord
        print(f"[ok]   discord.py {discord.__version__}")
    except ImportError:
        ok = False
        print("[todo] discord.py not installed: python -m pip install discord.py==2.7.1")
    print("[ok]   tracker API answering" if TrackerClient().running() is not None
          else "[info] tracker API not answering (start_tracker.ps1) -- the bot then posts nothing")
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser(description="Candle's Discord bot (watch-only).")
    ap.add_argument("--check", action="store_true", help="check the setup without connecting to Discord")
    ap.add_argument("--test-channel", action="store_true", help="dry run: only the two private test channels")
    ap.add_argument("--dir", default=str(BOT_DIR), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    utf8_output()
    if a.check:
        return 0 if check(a.dir) else 1
    from discord_bot.app import main as run_bot
    try:
        run_bot(test_mode=a.test_channel)
    except ConfigError as e:
        print(f"can't start: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
