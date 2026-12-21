import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import json
import subprocess
import tempfile
from tests._t import run
from discord_bot import guess, texts
from discord_bot.config import ConfigError, load_config, load_token
from discord_bot.core import Runner
from discord_bot.handlers import Msg
from discord_bot.state import State

ROOT = pathlib.Path(__file__).resolve().parents[1]
PUMP = "E9uTKRzemitCqHivuL4d4MiRtY3hYUMrGTbJpEuXpump"
T = 1_800_000_000.0
GOOD = {"guild": "Candle", "channels": {"basic": "basic", "premium": "premium", "coin_scan": "coin-scan"},
        "premium_role": "Premium", "exempt_roles": ["Admin", "Mod"], "test_channel": "bot-test",
        "test_guard_channel": "bot-test-guard"}


def cfg_dir(conf=GOOD, token="tok-SECRET-123"):
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    root = pathlib.Path(d.name)
    if conf is not None:
        (root / "config.json").write_text(json.dumps(conf))
    if token is not None:
        (root / "secrets").mkdir()
        (root / "secrets" / "token.txt").write_text(token + "\n")
    return d, root


class FakeTracker:
    def __init__(self, coins):
        self.coins = coins

    def running(self):
        return self.coins

    def coin(self, mint):
        return None if self.coins is None else {"known": mint.endswith("pump"), "mint": mint}


class FakeDex:
    """Live numbers re-checked right before a post: still rising, big enough."""
    def lookup(self, mint):
        return {"name": "Coin", "symbol": "C", "mc": 30000.0, "vol": {"h1": 9000.0}, "chg": {"m5": 4.0, "h1": 160.0},
                "pc": (T - 1200) * 1000, "dex": "pumpfun"}, "ok"


def coin(i):
    return {"mint": f"MINT{i:040d}"[:44], "symbol": f"C{i}", "name": f"Coin {i}", "age_min": 20, "mc": 30000,
            "change_h1": 150, "change_m5": 5, "vol_h1": 5000, "graduated": False}


def runner(coins, test_mode=False):
    d, root = cfg_dir()
    r = Runner(load_config(root), State(root / "state.db"), FakeTracker(coins), FakeDex(), test_mode=test_mode)
    r.configure({"basic": "basic", "premium": "premium", "coin_scan": "coin-scan", "test": "bot-test",
                 "test_guard": "bot-test-guard"})          # channel ids (here equal to the names), as on_ready does
    return d, r


def msg(text, channel, **kw):
    base = dict(channel=channel, parent_channel=None, author_id=7, author_is_bot=False, is_webhook=False,
                is_system=False, is_dm=False, role_names={"Member"}, author_is_owner=False, text=text, edited=False)
    base.update(kw)
    return Msg(**base)


def test_config_errors():
    d, root = cfg_dir(conf=None)
    try:
        load_config(root)
        raise AssertionError("no config")
    except ConfigError as e:
        assert "config.example.json" in str(e)
    bad = json.loads(json.dumps(GOOD))
    del bad["channels"]["coin_scan"]
    d2, root2 = cfg_dir(conf=bad)
    try:
        load_config(root2)
        raise AssertionError("missing coin_scan")
    except ConfigError as e:
        assert "channels.coin_scan" in str(e)
    d3, root3 = cfg_dir(token=None)
    try:
        load_token(root3)
        raise AssertionError("no token")
    except ConfigError as e:
        assert str(e) == "Put the bot token in discord_bot/secrets/token.txt"
    d4, root4 = cfg_dir()
    assert load_token(root4) == "tok-SECRET-123"
    d5, r = runner([coin(1)])
    assert "SECRET" not in repr(load_config(root4)) and "SECRET" not in r.status_line(T)


def test_runner_tick_posts_and_spacing():
    d, r = runner([coin(1), coin(2)])
    first = r.tick(T)
    assert [a[0] for a in first] == ["post", "watch"] and first[0][:2] == ("post", "basic")   # + the holders log line
    assert first[0][3] == coin(1)["mint"]
    assert first[0][2]["footer"] == texts.LABEL_NO_GUESS                       # the short card (20 Oct); no px: no guess
    r.accepted(first[0][3], T)
    assert r.tick(T + 60) == []
    second = r.tick(T + 120)
    assert second[0][3] == coin(2)["mint"]


class PxDex(FakeDex):
    def lookup(self, mint):
        d, status = super().lookup(mint)
        return dict(d, px=0.00003), status


def test_accepted_logs_the_guess():
    """26 Oct: the guess line each post showed, and its inputs, are kept (kv guess:<message_id>) to score it later."""
    d, r = runner([coin(1)])
    r.dex = PxDex()
    post = [o for o in r.tick(T) if o[0] == "post"][0]
    assert "Guess: peaks ~1.3x · 1 in 4 posts like this reached 2x" in post[2]["description"]   # 1 h +160%: hint group
    r.accepted(post[3], T, channel="basic", message_id="m1", meta=post[4])
    assert json.loads(r.state.get("guess:m1")) == {"group": "hint", "peak": 1.3, "one_in": 4, "h1": 160.0,
                                                   "v": guess.VERSION,
                                                   "line": "Guess: peaks ~1.3x · 1 in 4 posts like this reached 2x"}
    assert r.state.get("volmc:m1") is not None                                   # the tuner's record is still kept
    r.accepted(post[3], T, channel="basic", message_id="m2", meta=dict(post[4], guess=None))
    assert r.state.get("guess:m2") is None                                       # no guess (e.g. no MC): nothing logged


class NumbersDex(FakeDex):
    def __init__(self, **chg_mc):
        self.mc, self.m5 = chg_mc.get("mc", 30000.0), chg_mc.get("m5", 4.0)

    def lookup(self, mint):
        d, status = super().lookup(mint)
        return dict(d, mc=self.mc, chg={"m5": self.m5, "h1": 160.0}), status


def test_runner_callouts_skip_small_and_falling_coins():
    small = dict(coin(1), mc=24000)                                    # the list says under $25K: never queued
    d, r = runner([small])
    assert r.tick(T) == [] and len(r.queue) == 0
    for dex in (NumbersDex(mc=24000.0), NumbersDex(m5=-10.0)):         # live check: shrank under $25K, or falling now
        d2, r2 = runner([coin(1)])
        r2.dex = dex
        assert r2.tick(T) == [] and len(r2.queue) == 0
    d3, r3 = runner([coin(1)])
    r3.dex = NumbersDex(mc=25000.0, m5=-9.9)                           # right at the bar: posted
    assert [a[0] for a in r3.tick(T)].count("post") == 1


def test_runner_tracker_offline_posts_nothing():
    d, r = runner(None)
    assert r.tick(T) == [] and "tracker=offline" in r.status_line(T)


def test_runner_test_channel_mode():
    d, r = runner([coin(1)], test_mode=True)
    assert r.tick(T)[0][1] == "bot-test"                                       # posts only to the private test channel
    assert r.decide_message(msg(PUMP, "bot-test"), T)[0][0] == "reply"          # scans only in the test channel
    assert r.decide_message(msg(PUMP, "coin-scan"), T) == []                    # the real channels are left alone
    assert r.decide_message(msg(PUMP, "general"), T) == []
    assert r.decide_message(msg(PUMP, "bot-test-guard"), T)[0] == ("delete",)   # the guard acts only in its test channel
    d2, live = runner([coin(1)])
    assert live.decide_message(msg(PUMP, "general"), T)[0] == ("delete",)
    assert live.decide_message(msg(PUMP, "coin-scan"), T)[0][0] == "reply"


def test_scripts_exist_and_gitignore():
    assert (ROOT / "start_discord.ps1").exists() and (ROOT / "stop_discord.ps1").exists()
    ignore = (ROOT / ".gitignore").read_text()
    assert "discord_bot/secrets/" in ignore and "discord_bot/config.json" in ignore
    assert (ROOT / "discord_bot" / "config.example.json").exists() and (ROOT / "discord_bot" / "README.md").exists()


def test_check_mode_lists_what_is_missing():
    r = subprocess.run([sys.executable, "-m", "discord_bot", "--check", "--dir", tempfile.mkdtemp()], cwd=ROOT,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "config.json" in r.stdout and "token" in r.stdout


def test_to_embed():
    from discord_bot.app import to_embed
    e = to_embed({"title": "Running now: X ($X)", "fields": [("Contract address", PUMP), ("Age", "3 min")],
                  "footer": "Already moving -- not a prediction. Not financial advice."})
    assert e.title.startswith("Running now") and e.fields[0].value == PUMP and "not a prediction" in e.footer.text


if __name__ == "__main__": run(globals())
