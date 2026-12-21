import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from tests._t import run
from discord_bot import texts
from discord_bot.handlers import Msg, Rules, decide
from discord_bot.limits import PerKeyLimit

PUMP = "E9uTKRzemitCqHivuL4d4MiRtY3hYUMrGTbJpEuXpump"
PUMP2 = "GTWq3WCVkMwter5aUw49zchzx25yfGGjr7GxYYPjpump"
WALLET = "9sHpTfmVpCfP2zexRNK6j38NBchMv1RWpdXPK5NEcZan"
WALLETS = ["9sHpTfmVpCfP2zexRNK6j38NBchMv1RWpdXPK5NEcZa" + c for c in "bcdefg"]
RULES = Rules(scan_channel="coin-scan", exempt_roles={"Admin", "Mod"}, bot_channels={"basic", "premium"})
T = 1_800_000_000.0


def msg(text, channel="coin-scan", **kw):
    base = dict(channel=channel, parent_channel=None, author_id=7, author_is_bot=False, is_webhook=False,
                is_system=False, is_dm=False, role_names={"Member"}, author_is_owner=False, text=text, edited=False)
    base.update(kw)
    return Msg(**base)


def go(m, limit=None, known=lambda a: a.endswith("pump")):
    return decide(m, RULES, scan=lambda a: {"title": a}, known=known, user_limit=limit or PerKeyLimit(5, 60), now=T)


def test_scan_replies():
    assert go(msg(f"{PUMP} and {WALLET}")) == [("reply", {"title": PUMP}, PUMP), ("reply", {"title": WALLET}, WALLET)]
    many = " ".join([PUMP, PUMP2] + WALLETS[:2])
    assert [a[0] for a in go(msg(many))] == ["reply"] * 3
    assert go(msg("gm frens")) == []


def test_scan_rate_limit():
    lim = PerKeyLimit(5, 60)
    for w in WALLETS[:5]:
        assert go(msg(w), lim)[0][0] == "reply"
    assert go(msg(WALLETS[5]), lim) == [("note", texts.NOTE_SCAN_LIMIT)]


def test_guard_removes_known_coins():
    assert go(msg(f"aped {PUMP}", channel="general")) == [("delete",), ("notice", texts.NOTICE_USE_SCAN, 10)]
    assert go(msg(f"send to {WALLET}", channel="general")) == []
    assert go(msg(f"ca {WALLET}", channel="general"), known=lambda a: True)[0] == ("delete",)   # tracker knows it


def test_guard_checks_edits():
    assert go(msg(f"edit {PUMP}", channel="general", edited=True))[0] == ("delete",)
    assert go(msg(f"edit {PUMP}", channel="coin-scan", edited=True)) == []    # edits in #coin-scan aren't re-scanned


def test_exemptions():
    assert go(msg(PUMP, channel="general", author_is_owner=True)) == []
    assert go(msg(PUMP, channel="general", role_names={"Mod"})) == []
    assert go(msg(PUMP, channel="general", role_names={"Member"}))[0] == ("delete",)


def test_ignores_webhooks_system_and_dms():
    for kw in ({"is_webhook": True}, {"is_system": True}, {"is_dm": True}, {"author_is_bot": True}):
        assert go(msg(PUMP, channel="general", **kw)) == [], kw
        assert go(msg(PUMP, channel="coin-scan", **kw)) == [], kw


def test_thread_counts_as_parent():
    assert go(msg(PUMP, channel="thread-1", parent_channel="coin-scan"))[0][0] == "reply"
    assert go(msg(PUMP, channel="thread-2", parent_channel="general"))[0] == ("delete",)


def test_scan_note_once_per_window():
    lim, notes = PerKeyLimit(5, 60), PerKeyLimit(1, 60)
    for w in WALLETS[:5]:
        decide(msg(w), RULES, scan=lambda a: {"title": a}, known=lambda a: True, user_limit=lim, now=T, note_limit=notes)
    first = decide(msg(WALLETS[5]), RULES, scan=lambda a: {}, known=lambda a: True, user_limit=lim, now=T, note_limit=notes)
    second = decide(msg(WALLET), RULES, scan=lambda a: {}, known=lambda a: True, user_limit=lim, now=T + 1, note_limit=notes)
    assert first == [("note", texts.NOTE_SCAN_LIMIT)] and second == []          # one polite note, not one per message


def test_honeypot_hit():
    from discord_bot.handlers import honeypot_hit
    pot, exempt = "pot", {"Admin", "Mod"}
    assert honeypot_hit(msg("hi", channel="pot"), pot, exempt)                                # any text, even no CA
    assert honeypot_hit(msg("hi", channel="thread9", parent_channel="pot"), pot, exempt)      # a thread in it too
    assert not honeypot_hit(msg("hi", channel="general"), pot, exempt)
    for kw in (dict(author_is_owner=True), dict(role_names={"Mod"}), dict(author_is_bot=True), dict(is_webhook=True),
               dict(is_system=True), dict(is_dm=True)):
        assert not honeypot_hit(msg("hi", channel="pot", **kw), pot, exempt), kw              # never these
    assert not honeypot_hit(msg("hi", channel="pot"), None, exempt)                          # no honeypot set up


if __name__ == "__main__": run(globals())

