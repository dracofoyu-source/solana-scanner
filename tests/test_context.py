import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from tests._t import run
from tracker.context import Context, norm

T = 1_000_000


def coin(mint, created, creator="X", name="Coin", symbol="CN"):
    return {"mint": mint, "created": created, "creator": creator, "name": name, "symbol": symbol}


def test_norm():
    assert norm("Goose!! ") == "goose" and norm("G O O S E") == "goose" and norm(None) == "" and norm("🚀") == ""


def test_creator_history_past_only():
    c = Context()
    c.add_launch(coin("A", T)); c.add_graduation("X", T + 50)
    c.add_launch(coin("B", T + 100))
    c.add_graduation("X", T + 5000)                      # a graduation after C's launch must not count for C
    got = c.at(coin("C", T + 200))
    assert (got["creator_launches"], got["creator_graduated"], got["creator_runners"]) == (2, 1, 0)
    assert c.at(coin("D", T + 10, creator="Y"))["creator_launches"] == 0


def test_same_name_windows():
    c = Context()
    c.add_launch(coin("a", T - 7000, name="Goose", symbol="AAA"))        # 1 h 57 min before: only in the 6 h window
    c.add_launch(coin("b", T - 100, name="goose!", symbol="BBB"))
    c.add_launch(coin("c", T - 50, name="Other", symbol="GOOSE"))        # same ticker counts too
    c.add_launch(coin("d", T - 40, name="Other", symbol="ZZZ"))
    got = c.at(coin("new", T, name="Goose", symbol="GOOSE"))
    assert (got["same_name_1h"], got["same_name_6h"]) == (2, 3)


def test_bot_wallets_window():
    c = Context()
    for i in range(5):                                   # wallet 9 trades 5 different coins in the last hour
        c.add_trades(f"m{i}", [(T - 1000 + i, 9, "b", 1.0, 1.0, 1e-8, "c", 1)])
    for i in range(4):                                   # wallet 8: only 4 coins
        c.add_trades(f"n{i}", [(T - 500 + i, 8, "b", 1.0, 1.0, 1e-8, "c", 1)])
    for i in range(6):                                   # wallet 7: 6 coins, but more than an hour ago
        c.add_trades(f"o{i}", [(T - 5000 + i, 7, "b", 1.0, 1.0, 1e-8, "c", 1)])
    c.add_trades("late", [(T + 30, 8, "b", 1.0, 1.0, 1e-8, "c", 1)])     # after the launch: not known yet
    bots = c.at(coin("new", T))["bot_wallets"]
    assert 9 in bots and 8 not in bots and 7 not in bots


def test_proven_wallets_only_after_grade_time():
    c = Context()
    c.add_runner(T, {11, 12}, creator="R")               # a runner launched at T; its grade exists at T + 25.5 h
    assert c.at(coin("early", T + 2 * 3600))["proven_wallets"] == set()
    later = c.at(coin("later", T + 26 * 3600, creator="R"))
    assert later["proven_wallets"] == {11, 12} and later["creator_runners"] == 1


def test_runner_visible_at_real_grade_time():
    c = Context()
    c.add_runner(T, {11}, "R", visible_at=T + 40 * 3600)     # the grade really landed 40 h after launch
    assert c.at(coin("early", T + 30 * 3600))["proven_wallets"] == set()
    later = c.at(coin("later", T + 41 * 3600, creator="R"))
    assert later["proven_wallets"] == {11} and later["creator_runners"] == 1


def test_trades_enter_bot_window_when_downloaded():
    c = Context()
    for i in range(5):                                   # wallet 9 trades 5 coins, but they're downloaded at T + 500
        c.add_trades(f"m{i}", [(T - 1000 + i, 9, "b", 1.0, 1.0, 1e-8, "c", 1)], seen_at=[T + 500])
    assert 9 not in c.at(coin("new", T))["bot_wallets"]
    assert 9 in c.at(coin("newer", T + 600))["bot_wallets"]


if __name__ == "__main__": run(globals())
