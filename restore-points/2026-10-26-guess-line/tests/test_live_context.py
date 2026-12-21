import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import tempfile
import pandas as pd
from tests._t import run
import tests.test_dataset as TD
from tests.test_dataset import DAY0, NOW, fetch, gz, mint, snap_row, tr
from tracker.context import BOT_MIN_COINS
from tracker.dataset import CLUE_COLUMNS
from tracker.features import CTX_KEYS, TRADE_KEYS
from tracker.live_context import (COINS_KEEP_S, NAMES_KEEP_S, SNAP_WAIT_S, TEN_FALLBACK_S, LiveContext, events_between,
                                  replay)


def _live(root, start, end, cache):
    lc, report = LiveContext.rebuild(root, start, cache_path=cache)
    rows = replay(lc, events_between(root, start, end), end)
    return lc, report, rows


GRADE_AT = DAY0 + 3600 + 26 * 3600            # R's 24 h grade (its 5-minute candles) lands here
S_AT = DAY0 + 49 * 3600                        # a later coin by R's creator, bought by one of R's early buyers


def _fixture_with_a_proven_wallet():
    """The lab fixture + R's grade time + coin S: makes proven wallets and creator runners really show up."""
    d, root = TD.fixture()
    gz(root / "candles" / f"{TD.day(GRADE_AT)}.jsonl.gz",
       [{"mint": mint("R"), "interval": "5m", "fetched": GRADE_AT, "candles": []}])
    s = TD.Store(root)
    ids = s.wallet_ids(["CR", "w1", "w2"])
    s.add_coin({"mint": mint("S"), "name": "name S", "symbol": "S", "sol_amount": 1.0, "created": S_AT, "creator": "CR",
                "trades_saved": 2, "peak_m5": 60, "trade_fetches": 1})
    s.close()
    gz(root / "trades" / f"{TD.day(S_AT)}.jsonl.gz", [fetch(mint("S"), S_AT, [tr(S_AT, -1, ids[0]), tr(S_AT, 20, ids[1])])])
    gz(root / "snapshots" / f"{TD.day(S_AT)}.jsonl.gz", [snap_row(mint("S"), S_AT, 60)])
    return d, root


def _recorded(root):
    """The lab's build on root with every Context.at() answer recorded (like test_dataset._recorded_build)."""
    seen = {}

    class Recording(TD.Context):
        def at(self, coin):
            known = super().at(coin)
            seen[coin["mint"]] = (dict(coin), TD.copy.deepcopy(known))
            return known

    real, TD.ds.Context = TD.ds.Context, Recording
    try:
        summary = TD.build_dataset(root, root / "lab" / "rec.csv.gz", DAY0, NOW, now=NOW)
    finally:
        TD.ds.Context = real
    return summary, pd.read_csv(root / "lab" / "rec.csv.gz", float_precision="round_trip"), seen


def _compare(root, df, seen, rows):
    non_trade = [k for k in CLUE_COLUMNS if k not in TRADE_KEYS]
    got = [r for r in rows if r.row is not None]
    for r in got:
        lab = df[(df["mint"] == r.mint) & (df["moment"] == r.moment)].iloc[0]
        batch_known = seen[r.mint][1]
        assert {k: r.known[k] for k in CTX_KEYS} == {k: batch_known[k] for k in CTX_KEYS}, (r.mint[:1], r.moment)
        assert set(r.known["bot_wallets"]) == set(batch_known["bot_wallets"]), (r.mint[:1], r.moment)
        on_time = r.moment == 10 or r.row["meta_trades_ok"] == 1
        expect = set(batch_known["proven_wallets"]) & {x[1] for x in lc_trades(root, r.mint)}
        if on_time:                                                 # live asks only about traders it has by then
            assert r.known["proven_wallets"] == expect, (r.mint[:1], r.moment)
        else:
            assert r.known["proven_wallets"] <= expect, (r.mint[:1], r.moment)
        keys = [k for k in r.row if k not in TD.BATCH_ONLY] if on_time else non_trade
        for k in keys:
            assert TD._same(lab[k], r.row[k]), (r.mint[:1], r.moment, k, lab[k], r.row[k])
        if not on_time:
            assert all(r.row[k] is None for k in TRADE_KEYS)
    assert all(r.scored_at >= r.due for r in rows)
    return got


def test_replay_with_proven_wallets_and_creator_runners():
    """Coin S launches after R's grade: R's early buyer counts as proven and R's creator has one runner -- live and
    lab agree on it (the plain fixture never gets that far: R's grade would land after its last coin)."""
    d, root = _fixture_with_a_proven_wallet()
    summary, df, seen = _recorded(root)
    lc, report, rows = _live(root, DAY0, NOW, root / "live" / "cache.json")
    got = _compare(root, df, seen, rows)
    assert len(got) == len(df)
    s10 = next(r for r in got if r.mint == mint("S") and r.moment == 10)
    assert s10.row["proven_buyers"] == 1 and s10.known["creator_runners"] == 1 and s10.known["creator_launches"] == 2


def test_restart_with_history_and_cache():
    """Restarted two days in -- the early coins are history (from the database, judged and cached), not replayed --
    the later rows equal never stopping; a second restart from the cache gives the same."""
    d, root = _fixture_with_a_proven_wallet()
    _, _, rows1 = _live(root, DAY0, NOW, pathlib.Path(tempfile.mkdtemp()) / "c.json")
    first = {(r.mint, r.moment): r for r in rows1}
    x = S_AT - 600
    cache = pathlib.Path(tempfile.mkdtemp()) / "c.json"
    for attempt in ("no cache", "cache"):
        lc, report, rows2 = _live(root, x, NOW, cache)
        assert report["cache"] == ("no cache yet: built" if attempt == "no cache" else "cache used")
        assert {(r.mint, r.moment) for r in rows2} == {k for k, r in first.items() if r.due > x}
        for r in rows2:
            a = first[(r.mint, r.moment)]
            assert r.row == a.row and r.known == a.known, (attempt, r.mint[:1], r.moment)
        assert mint("O") in lc.old and mint("U") in lc.old


def test_replay_matches_the_lab():
    """Saved data replayed as if live (rebuilt empty at DAY0) gives every coin the lab's 'known before launch' and the
    lab's rows: whole rows at 10 min (or once a download has landed), the non-trade clues at 2 and 5 min."""
    d, root, summary, df, seen = TD._recorded_build()
    lc, report, rows = _live(root, DAY0, NOW, root / "live" / "cache.json")
    got = _compare(root, df, seen, rows)
    assert len(got) == len(df) and report["young"] == 0


def lc_trades(root, m):
    trades, _ = TD.load_trades(root, {m})
    return trades.get(m, [])


def test_restart_midway_changes_nothing():
    """Rebuilt from the saved files at X (half-way through the launches) and carried on, the rows after X are the same
    as never stopping; the rows that came due before X are skipped (they'd be late) and counted."""
    d, root = TD.fixture()
    cache = pathlib.Path(tempfile.mkdtemp()) / "c.json"
    _, _, rows1 = _live(root, DAY0, NOW, cache)
    first = {(r.mint, r.moment): r for r in rows1}
    x = DAY0 + 3600 + 450
    lc2, report, rows2 = _live(root, x, NOW, pathlib.Path(tempfile.mkdtemp()) / "c.json")
    assert report["rows_skipped"] > 0 and len(rows2) + report["rows_skipped"] == len(rows1)
    for r in rows2:
        a = first[(r.mint, r.moment)]
        assert r.row == a.row and r.known == a.known, (r.mint[:1], r.moment)


def _coin(tag, created, creator="C1", name=None, sol=1.0):
    return {"mint": mint(tag), "created": created, "creator": creator, "name": name or f"name {tag}", "symbol": tag,
            "sol_amount": sol, "instant": 0, "migrated": None}


def _snap(tag, created, sec, pc_age_s=0.5):
    s = snap_row(mint(tag), created, sec)
    s["pairs"][0]["pc"] = (created - pc_age_s) * 1000
    return s


def test_old_token_taken_back_out():
    t = DAY0 + 3600
    lc = LiveContext()
    lc.launch(_coin("A", t, name="Foo"))
    lc.launch(_coin("B", t + 30))
    lc.snapshot(_snap("A", t, 60, pc_age_s=400 * 86400))        # A's pair is 400 days old: an old token
    lc.launch(_coin("C", t + 90, name="Foo"))
    for tag, created in (("B", t + 30), ("C", t + 90)):
        lc.snapshot(_snap(tag, created, 60))
    rows = {(r.mint, r.moment): r for r in lc.due(t + 400)}
    assert rows[(mint("B"), 2)].known["creator_launches"] == 0      # A no longer counts for its creator...
    assert rows[(mint("C"), 2)].known["same_name_1h"] == 0          # ...or its name
    assert mint("A") in lc.old


def _snaps_done(lc, tag, ages=(1, 2, 3, 5)):
    """The tracker finished these snapshot checkpoints (as it does for every coin)."""
    for a in ages:
        lc.dex_settled(mint(tag), a, 2)


def test_bot_wallets_frozen_at_launch():
    """A wallet that turns bot after a coin launched is not a bot for that coin; it is for coins launched after."""
    t = DAY0 + 3600
    lc = LiveContext()
    lc.launch(_coin("X", t))
    for i in range(BOT_MIN_COINS):                                 # wallet 77 trades in 5 coins, seen at t + 50
        lc.download(fetch(mint(f"Q{i}"), t - 600, [tr(t - 600, 590 + i, 77)], at=650))
    lc.launch(_coin("Y", t + 60))
    lc.due(t + 95)                                                  # bot wallets freeze 30 s after a launch
    assert 77 not in lc.young[mint("X")].bots and 77 in lc.young[mint("Y")].bots
    for tag, created in (("X", t), ("Y", t + 60)):
        lc.snapshot(_snap(tag, created, 60))
        _snaps_done(lc, tag)
        lc.download(fetch(mint(tag), created, [tr(created, 0, 1), tr(created, 20, 77)], at=640))
    rows = {(r.mint, r.moment): r for r in lc.due(t + 60 + 650)}
    assert rows[(mint("X"), 10)].row["bot_trade_share"] == 0 and 77 not in rows[(mint("X"), 2)].known["bot_wallets"]
    assert rows[(mint("Y"), 10)].row["bot_trade_share"] == 0.5


def test_proven_wallets_count_from_the_grade_time():
    t = DAY0 + 3600
    lc = LiveContext()
    runner = _coin("R", t - 90000, creator="CR")
    lc.coins[runner["mint"]] = runner
    assert lc.runner(runner["mint"], t + 100, [tr(runner["created"], 5, 31), tr(runner["created"], 9, 32)], coin=runner)
    for tag, created in (("E", t), ("L", t + 200)):
        lc.launch(_coin(tag, created))
        lc.snapshot(_snap(tag, created, 60))
        lc.download(fetch(mint(tag), created, [tr(created, 0, 9), tr(created, 30, 31)], at=640))
    rows = {(r.mint, r.moment): r for r in lc.due(t + 200 + TEN_FALLBACK_S)}
    assert rows[(mint("E"), 10)].known["proven_wallets"] == set()   # graded after E launched
    assert rows[(mint("L"), 10)].known["proven_wallets"] == {31}
    assert rows[(mint("L"), 10)].row["proven_buyers"] == 1 and rows[(mint("E"), 10)].row["proven_buyers"] == 0
    assert rows[(mint("L"), 2)].known["creator_runners"] == 0       # R's creator is CR, not C1


def test_ten_minute_row_waits_for_its_download():
    t = DAY0 + 3600
    lc = LiveContext()
    for tag in ("D", "S", "N"):
        lc.launch(_coin(tag, t))
        lc.snapshot(_snap(tag, t, 60))                              # busy: 41 trades in 5 minutes
        _snaps_done(lc, tag)
    first = lc.due(t + 600)
    assert {(r.mint, r.moment) for r in first} == {(mint(tag), m) for tag in "DSN" for m in (2, 5)}
    assert all(r.complete for r in first)
    lc.download(fetch(mint("D"), t, [tr(t, 0, 1), tr(t, 30, 2)], at=650))
    lc.settled(mint("S"), 10)                                       # the tracker skipped its download
    got = lc.due(t + 660)
    assert {r.mint for r in got} == {mint("D"), mint("S")} and all(r.complete for r in got)
    assert lc.due(t + TEN_FALLBACK_S - 1) == []
    late = lc.due(t + TEN_FALLBACK_S)
    assert [(r.mint, r.moment) for r in late] == [(mint("N"), 10)] and not lc.young
    assert late[0].complete is False                                # its download may still come: never alerts


def test_quiet_coin_ten_minute_row_needs_no_download():
    """Not busy by 10 min: no download can change its row, so it is scored (and complete) right after T."""
    t = DAY0 + 3600
    lc = LiveContext()
    lc.launch(_coin("Q", t))
    lc.snapshot(snap_row(mint("Q"), t, 60, m5=3))                   # 4 trades in 5 minutes: quiet
    _snaps_done(lc, "Q")
    rows = {r.moment: r for r in lc.due(t + 600 + 3)}
    assert set(rows) == {2, 5, 10} and rows[10].complete and rows[10].row["busy_by_t"] == 0


def test_rows_wait_for_their_snapshots():
    """A row is scored once every snapshot due before T is done -- or, at SNAP_WAIT_S, marked incomplete."""
    t = DAY0 + 3600
    lc = LiveContext()
    lc.launch(_coin("A", t))
    lc.snapshot(_snap("A", t, 60))                                  # age 1 done; ages 2 and 3 still out
    assert [r.moment for r in lc.due(t + 120 + 3)] == [2]
    assert lc.due(t + 300 + 3) == []                                # the 5-minute row waits for ages 2 and 3
    lc.dex_settled(mint("A"), 2, 3)
    lc.dex_settled(mint("A"), 3, 4)                                 # skipped / dropped count as done
    assert [(r.moment, r.complete) for r in lc.due(t + 300 + 4)] == [(5, True)]
    lc.launch(_coin("B", t + 1))
    lc.snapshot(_snap("B", t + 1, 60))
    late = [r for r in lc.due(t + 1 + 300 + SNAP_WAIT_S) if r.mint == mint("B") and r.moment == 5]
    assert len(late) == 1 and late[0].complete is False


def test_a_download_heard_twice_counts_once():
    t = DAY0 + 3600
    lc = LiveContext()
    lc.launch(_coin("A", t))
    row = fetch(mint("A"), t, [tr(t, 0, 1), tr(t, 30, 2)], at=650)
    lc.download(row)
    lc.download(dict(row))
    y = lc.young[mint("A")]
    assert len(y.fetches) == 1 and len(y.trades) == 2 and lc.stats["downloads_twice"] == 1
    assert len(lc.w.pending_trades) == 2


def test_graduations_count_only_when_earned():
    t = DAY0 + 3600
    lc = LiveContext()
    lc.launch(_coin("G", t))
    lc.migrate(mint("G"), t + 900, 0)
    lc.launch(_coin("I", t + 10, creator="C2", sol=85))
    lc.migrate(mint("I"), t + 12, 1)
    old = _coin("Z", t - 5 * 86400, creator="C3")                   # no longer kept: the database row comes along
    lc.migrate(old["mint"], t + 950, 0, coin=old)
    for tag, creator in (("H", "C1"), ("J", "C2"), ("K", "C3")):
        lc.launch(_coin(tag, t + 1000, creator=creator))
        lc.snapshot(_snap(tag, t + 1000, 60))
    rows = {r.mint: r.known for r in lc.due(t + 1160) if r.moment == 2}
    assert rows[mint("H")]["creator_graduated"] == 1 and rows[mint("J")]["creator_graduated"] == 0
    assert rows[mint("K")]["creator_graduated"] == 1


def test_prune_keeps_only_what_rows_can_need():
    t = DAY0 + 3600
    lc = LiveContext()
    lc.launch(_coin("P", t, name="Old name"))
    lc.launch(_coin("Q", t + NAMES_KEEP_S + 10, name="New name"))
    lc.prune(t + NAMES_KEEP_S + 20)
    assert set(lc.k.names) == {"newname", "q"}                      # P's name and symbol are older than 7 h
    lc.due(t + COINS_KEEP_S + 3600)
    lc.prune(t + COINS_KEEP_S + 3600)
    assert not lc.k.names and set(lc.coins) == {mint("Q")} and not lc.young   # P is 4 days old, Q isn't yet
    assert lc.k.launches["C1"] == [t, t + NAMES_KEEP_S + 10]        # launch counts are for all time


def test_cache_remembers_finished_days():
    """The first start reads every day file and caches the finished days; the next one reads far fewer and agrees."""
    d, root = TD.fixture()
    cache = root / "live" / "cache.json"
    lc1, rep1 = LiveContext.rebuild(root, NOW, cache_path=cache)
    assert cache.exists() and rep1["cache"] == "no cache yet: built"
    lc2, rep2 = LiveContext.rebuild(root, NOW, cache_path=cache)
    assert rep2["cache"] == "cache used" and rep2["files_read"] < rep1["files_read"]
    assert lc1.old == lc2.old == {mint("O"), mint("U")}
    assert lc1.proven_at == lc2.proven_at and lc1.k.launches == lc2.k.launches and lc1.k.runners == lc2.k.runners


def test_late_runner_after_its_day_was_cached():
    """A coin graded a runner after its day was cached still gets its first trades read (from its own day files)."""
    d, root = TD.fixture()
    cache = root / "live" / "cache.json"
    s = TD.Store(root)
    s.put_grade(mint("K"), 2, TD.grade(0))
    s.close()
    LiveContext.rebuild(root, NOW, cache_path=cache)
    s = TD.Store(root)
    for m in (2, 5, 10):
        s.put_grade(mint("K"), m, TD.grade(1))                     # K turns out a runner after the cache was written
    s.close()
    lc, _ = LiveContext.rebuild(root, NOW, cache_path=cache)
    assert 5 in lc.proven_at                                        # K's early buyer (wallet 5 at +30 s)


def test_runner_counted_once():
    t = DAY0 + 3600
    lc = LiveContext()
    runner = _coin("R", t - 90000, creator="CR")
    trades = [tr(runner["created"], 5, 31)]
    assert lc.runner(runner["mint"], t + 500, trades, coin=runner)
    assert not lc.runner(runner["mint"], t + 600, trades, coin=runner)     # a later grade time: already counted
    assert lc.runner(runner["mint"], t + 100, trades, coin=runner)         # an earlier one moves it
    assert lc.k.runners["CR"] == [t + 100] and lc.proven_at[31] == t + 100


def test_cache_keeps_runners_without_trades():
    """A runner with no saved trades is cached as such: the next start doesn't read its finished day again."""
    d, root = TD.fixture()
    s = TD.Store(root)
    for m in (2, 5, 10):
        s.put_grade(mint("Q"), m, TD.grade(1))                     # Q never had a trade download
    s.close()
    cache = root / "live" / "cache.json"
    LiveContext.rebuild(root, NOW, cache_path=cache)
    read = []
    real = TD.ds._files

    def spy(data_dir, kind, days=None):
        read.append((kind, None if days is None else sorted(days)))
        return real(data_dir, kind, days)
    import tracker.live_context as L
    L._files = spy
    try:
        LiveContext.rebuild(root, NOW, cache_path=cache)
    finally:
        L._files = real
    assert all(days is not None and min(days) > TD.day(DAY0) for _, days in read), read


def test_late_grab_shows_an_old_token():
    """A grab that lands after the coin's rows were out still takes an old token back out of the counts."""
    t = DAY0 + 3600
    lc = LiveContext()
    lc.launch(_coin("A", t, name="Foo"))
    lc.due(t + TEN_FALLBACK_S + 1)                                  # no download came: its rows are out, A not young
    assert mint("A") not in lc.young and lc.k.launches["C1"] == [t]
    lc.download(fetch(mint("A"), t, [tr(t, -1200, 7), tr(t, 30, 5)], at=TEN_FALLBACK_S + 30))
    assert mint("A") in lc.old and lc.k.launches["C1"] == [] and not lc.w.pending_trades


if __name__ == "__main__": run(globals())
