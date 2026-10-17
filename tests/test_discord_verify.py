"""The ✅ gate's pure decisions (discord_bot/verify.py), its settings and its memory -- no Discord."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import io
import json
import tempfile
from tests._t import run
from discord_bot import texts, verify
from discord_bot.config import ConfigError, load_config
from discord_bot.state import State
from discord_bot.verify import RoleInfo

BASE = {"channels": {"basic": "basic", "premium": "premium", "coin_scan": "coin-scan"}, "premium_role": "Premium"}
ROLES = [RoleInfo(1, "@everyone", 0), RoleInfo(2, "Candled BOT", 5), RoleInfo(3, "member", 3), RoleInfo(4, "OWNER", 9)]


def conf(**extra):
    root = pathlib.Path(tempfile.mkdtemp())
    (root / "config.json").write_text(json.dumps(dict(BASE, **extra)), encoding="utf-8")
    return root


def test_pick_role():
    assert verify.pick_role(ROLES, "member") == (ROLES[2], None)
    role, problem = verify.pick_role(ROLES, "Member")                      # names are exact, like Discord shows them
    assert role is None and "no role named 'Member'" in problem
    twins = ROLES + [RoleInfo(5, "member", 1)]
    role, problem = verify.pick_role(twins, "member")                       # the owner's server has two 'member' roles
    assert role is None and "2 roles are named 'member'" in problem and "rename" in problem


def test_pick_role_after_a_rename():
    roles = [RoleInfo(1, "@everyone", 0), RoleInfo(3, "verified", 3)]         # 'member' was renamed 'verified'
    assert verify.pick_role(roles, "member", ids={3}) == (roles[1], None)      # the role that had the name
    twins = roles + [RoleInfo(5, "member-old", 1)]                            # both 'member' roles renamed
    role, problem = verify.pick_role(twins, "member", ids={3, 5})
    assert role is None and "2 roles were named 'member'" in problem


def test_permission_problem():
    member = ROLES[2]
    assert verify.permission_problem(member, bot_top_position=5, bot_can_manage_roles=True) is None
    assert "Manage Roles" in verify.permission_problem(member, 5, False)
    assert "above 'member'" in verify.permission_problem(member, 3, True)   # same height is not enough
    assert "above 'member'" in verify.permission_problem(member, 1, True)


def test_reaction_action():
    kw = dict(gate_message_id=555, bot_user_id=900)
    assert verify.reaction_action(555, "✅", 7, False, True, **kw) == "add"
    assert verify.reaction_action(555, "✅", 7, False, False, **kw) == "remove"
    assert verify.reaction_action("555", "✅", 7, False, True, **kw) == "add"      # ids compare as text
    assert verify.reaction_action(556, "✅", 7, False, True, **kw) is None         # another message
    assert verify.reaction_action(555, "❌", 7, False, True, **kw) is None         # another emoji
    assert verify.reaction_action(555, "✅", 900, False, True, **kw) is None       # the bot's own ✅
    assert verify.reaction_action(555, "✅", 8, True, True, **kw) is None          # other bots
    assert verify.reaction_action(555, "✅", 7, False, True, gate_message_id=None, bot_user_id=900) is None


def test_config_verify_section():
    c = load_config(conf(verify={"channel": "#rules", "role": " member "}))
    assert (c.verify_channel, c.verify_role) == ("rules", "member")
    off = load_config(conf())
    assert off.verify_channel is None and off.verify_role is None          # no section: the gate is simply off
    for bad in ({"channel": "rules"}, {"role": "member"}, {"channel": "", "role": "member"}, "rules"):
        try:
            load_config(conf(verify=bad))
            raise AssertionError(f"accepted {bad!r}")
        except ConfigError as e:
            assert "verify" in str(e)


def test_gate_never_gives_premium_or_exempt_roles():
    for role in ("Premium", "Mod"):                                         # a typo must not hand out paid access
        try:
            load_config(conf(exempt_roles=["Mod"], verify={"channel": "rules", "role": role}))
            raise AssertionError(f"accepted {role}")
        except ConfigError as e:
            assert "verify" in str(e) and role in str(e)
    assert verify.unsafe_role(RoleInfo(3, "member", 3)) is None
    problem = verify.unsafe_role(RoleInfo(3, "member", 3, powerful=True))
    assert "moderator" in problem and "'member'" in problem
    problem = verify.unsafe_role(RoleInfo(8, "member", 6), protected_ids={8})   # Premium renamed to 'member'
    assert "Premium" in problem and "'member'" in problem
    assert verify.unsafe_role(RoleInfo(3, "member", 3), protected_ids={8}) is None


def test_config_honeypot():
    assert load_config(conf(honeypot="#\U0001f36fhoneypot")).honeypot_channel == "\U0001f36fhoneypot"
    assert load_config(conf()).honeypot_channel is None and load_config(conf(honeypot="")).honeypot_channel is None
    assert load_config(conf(honeypot=["x"])).honeypot_channel is None             # not a name: no honeypot


def test_state_remembers_values():
    path = pathlib.Path(tempfile.mkdtemp()) / "state.db"
    s = State(path)
    assert s.get("gate_message:80") is None
    s.put("gate_message:80", "12345")
    s.put("gate_message:80", "67890")
    s.close()
    assert State(path).get("gate_message:80") == "67890"                   # survives a restart


def test_verify_text():
    t = texts.VERIFY_MESSAGE
    assert verify.EMOJI in t and "verify" in t.lower()
    assert not [w for w in texts.BANNED_WORDS if w in t.lower()]
    assert "#basic" not in texts.PIN_BASIC and "#premium" not in texts.PIN_PREMIUM   # the channels have other names


def test_log_survives_emoji_on_a_windows_stream():
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252")                      # what a hidden start gives Python on Windows
    from discord_bot.__main__ import utf8_output
    utf8_output(stream)
    print("no channel named #\U0001f5e3️callouts ✅", file=stream, flush=True)
    assert "✅".encode("utf-8") in raw.getvalue()


if __name__ == "__main__": run(globals())
