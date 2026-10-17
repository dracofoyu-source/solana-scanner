import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import tempfile
import time
from tests._t import run
from tests.test_dataset import DAY0, gz, mint, snap_row, tr
from tracker.alerts import AlertBook
from tracker.dataset import load_trades
from tracker.live_context import TEN_FALLBACK_S
from tracker.live_tries import LiveTries, LiveTry
import tracker.scanner as S
from tracker.scanner import LIVE_MAX_LATE_S, LiveRunner, trades_of
from tracker.store import Store

T = DAY0 + 3600                                           # launch time of the test coins


def entry(try_id, idea_id, clue, kind, group, moment, thr):
    return {"try": try_id, "idea": {"id": idea_id, "clue": clue, "kind": kind, "group": group}, "moment": moment,
            "cutoff": None, "threshold": thr}


def fixed_tries(*entries, not_live=()):
    tries = LiveTries("live", "test ideas", "F1", [LiveTry(e) for e in entries], not_live)
    return lambda lab_dir, trade_feed: tries


NAME_IDEA = entry("H10a@T2", "H10a", "same_name_1h", "eq0", "all", 2, 0.0)
SOLD_IDEA = entry("H6@T10", "H6", "creator_sold", "eq0", "trade", 10, 0.0)


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def setup(*entries, not_live=(), before=None):
    d = pathlib.Path(tempfile.mkdtemp())
    clock = Clock(T - 60)
    store = Store(d, clock=clock)
    if before:
        before(store)
    logs = []
    runner = LiveRunner(store, d, d.parent / "lab-none", log=logs.append,
                        tries_loader=fixed_tries(*entries, not_live=not_live))
    runner.start(background=False)
    runner.tick(clock())
    assert runner.state == "on", runner.state
    return d, store, clock, runner, logs


def launch(store, tag, created, name=None, sol=1.0, creator=None):
    store.clock.t = created
    store.add_coin({"mint": mint(tag), "created": created, "creator": creator or f"C{tag}", "name": name or f"n{tag}",
                    "symbol": tag, "sol_amount": sol, "instant": 1 if sol >= 80 else 0})


def snapshot(store, tag, created, sec=60, m5=40):
    store.clock.t = created + sec
    store.append("snapshots", snap_row(mint(tag), created, sec, m5), created + sec)


def test_store_events_become_alerts():
    d, store, clock, runner, logs = setup(NAME_IDEA)
    launch(store, "A", T, name="Unique")
    launch(store, "B", T + 10, name="Unique")                      # a same-name coin an instant later
    launch(store, "I", T + 20, sol=85)                              # instant: the creator bought the whole curve
    for tag, created in (("A", T), ("B", T + 10), ("I", T + 20)):
        snapshot(store, tag, created)
    runner.tick(T + 120 + 29)
    assert runner.book.recent() == []                               # 2-minute rows wait 30 s for late snapshots
    runner.tick(T + 20 + 150)
    alerts = runner.book.recent()
    assert [(a["mint"], a["try_id"]) for a in alerts] == [(mint("A"), "H10a@T2")]
    a = alerts[0]
    assert a["reasons"] == ["No other coin with this name in the last hour"] and a["due_ts"] == T + 120
    assert a["created"] == T and a["ref_mc_usd"] == 9000 and a["ref_price_sol"] == 0.00001 and a["sol_usd"] == 150.0
    assert a["row"]["same_name_1h"] == 0 and any("ALERT H10a@T2" in l for l in logs)
    runner.tick(T + 20 + 151)
    assert len(runner.book.recent()) == 1                           # one alert per coin per idea
    runner._flush_counts(T + 200)
    c = runner.book.counts()
    day = AlertBook.day(T + 200)
    assert c[(day, "H10a@T2", "scored")] == 2 and c[(day, "H10a@T2", "fired")] == 1 and c[(day, "all", "excluded")] == 1


def test_late_rows_are_skipped_and_counted():
    d, store, clock, runner, logs = setup(NAME_IDEA)
    launch(store, "A", T, name="Unique")
    snapshot(store, "A", T)
    runner.tick(T + 120 + LIVE_MAX_LATE_S[2] + 1)                   # e.g. the PC slept through T
    assert runner.book.recent() == []
    runner._flush_counts(T + 400)
    assert runner.book.counts()[(AlertBook.day(T + 400), "H10a@T2", "late")] == 1


def test_ten_minute_trade_idea_after_its_download():
    d, store, clock, runner, logs = setup(SOLD_IDEA)
    launch(store, "A", T)
    snapshot(store, "A", T)
    ids = store.wallet_ids(["CA", "w1"])
    store.clock.t = T + 650
    store.append("trades", {"mint": mint("A"), "age": 10, "fetched": T + 650, "pages": 1, "complete": True,
                            "why": "busy", "new": [tr(T, 0, ids[0]), tr(T, 30, ids[1]), tr(T, 200, ids[1], "s")]},
                 T + 650)
    store.finish(mint("A"), "trades", 10, 2)
    runner.tick(T + 600 + 29)
    assert runner.book.recent() == []
    runner.tick(T + 660)
    alerts = runner.book.recent()
    assert [(a["try_id"], a["moment_min"]) for a in alerts] == [("H6@T10", 10)]
    assert alerts[0]["reasons"] == ["The creator hasn't sold"] and alerts[0]["row"]["n_trades"] == 3
    assert alerts[0]["ref_price_sol"] == tr(T, 200, 1)[5]          # the last trade by T


def test_started_with_history_and_events_during_the_start():
    """Saved before the start: in the files / database. Saved while the start-up runs: queued, then applied."""
    def before(store):
        launch(store, "A", T, name="Unique")
        snapshot(store, "A", T)

    real = S.LiveContext.rebuild

    def slow(*a, **k):
        out = real(*a, **k)
        launch(store_ref[0], "B", T + 30, name="Other")             # arrives while the start-up is reading files
        snapshot(store_ref[0], "B", T + 30)
        return out
    store_ref = []
    d = pathlib.Path(tempfile.mkdtemp())
    clock = Clock(T - 60)
    store = Store(d, clock=clock)
    store_ref.append(store)
    before(store)
    S.LiveContext.rebuild = slow
    try:
        runner = LiveRunner(store, d, d.parent / "lab-none", log=lambda m: None, tries_loader=fixed_tries(NAME_IDEA))
        runner.start(background=False)
    finally:
        S.LiveContext.rebuild = real
    runner.tick(T + 30 + 150)
    assert runner.state == "on"
    assert sorted(a["mint"] for a in runner.book.recent()) == sorted([mint("A"), mint("B")])


def test_anything_wrong_switches_the_live_part_off():
    d, store, clock, runner, logs = setup(NAME_IDEA)

    def boom(now):
        raise RuntimeError("test")
    runner.lc.due = boom
    runner.tick(T + 200)                                            # no exception reaches the tracker
    assert runner.state.startswith("off: RuntimeError") and store.listeners == [] and not runner.events
    launch(store, "Z", T + 300)                                     # recording goes on; nothing piles up
    assert store.coin(mint("Z")) is not None and not runner.events
    runner.tick(T + 400)
    assert runner.state.startswith("off") and any("switched off" in l for l in logs)


def test_failed_start_switches_off():
    d = pathlib.Path(tempfile.mkdtemp())
    store = Store(d, clock=Clock(T))
    real = S.LiveContext.rebuild
    S.LiveContext.rebuild = lambda *a, **k: 1 / 0
    try:
        runner = LiveRunner(store, d, d.parent / "lab-none", log=lambda m: None, tries_loader=fixed_tries(NAME_IDEA))
        runner.start(background=False)
    finally:
        S.LiveContext.rebuild = real
    runner.tick(T + 10)
    assert runner.state.startswith("off: start-up failed") and store.listeners == []


def test_runner_grade_proves_its_early_buyers():
    """A runner's grade: its downloads are read from its day files in the background, and its early buyers count as
    proven from its first 5-minute candle fetch (the lab's grade time)."""
    def before(store):
        launch(store, "R", T, creator="CR")
        ids = store.wallet_ids(["CR", "w1", "w2"])
        store.append("trades", {"mint": mint("R"), "age": 10, "fetched": T + 640, "pages": 1, "complete": True,
                                "why": "busy", "new": [tr(T, 0, ids[0]), tr(T, 20, ids[1]), tr(T, 700, ids[2])]},
                     T + 640)
    d = pathlib.Path(tempfile.mkdtemp())
    store = Store(d, clock=Clock(T + 700))
    before(store)
    runner = LiveRunner(store, d, d.parent / "lab-none", log=lambda m: None, tries_loader=fixed_tries(NAME_IDEA))
    runner.start(background=False)
    runner.tick(T + 700)
    g = T + 26 * 3600
    store.clock.t = g + 5
    store.append("candles", {"mint": mint("R"), "interval": "5m", "fetched": g, "candles": []}, g)
    for m in (2, 5):
        store.put_grade(mint("R"), m, {"runner": 1, "audit": 0, "entry": 1.0, "peak": 12.0})
    deadline = time.time() + 10
    while time.time() < deadline and runner.lc.stats["runners"] == 0:
        runner.tick(g + 10)
        time.sleep(0.05)
    assert runner.lc.stats["runners"] == 1 and runner.lc.proven_at == {2: g}   # not the creator, not after 10 min
    assert runner.lc.k.runners["CR"] == [g]


def test_fast_trade_reader_matches_the_lab():
    from tests.test_dataset import fixture
    d, root = fixture()
    for m in ("R", "N", "C", "O"):
        trades, _ = load_trades(root, {mint(m)})
        days = {p.name[:10] for p in (root / "trades").glob("*.jsonl.gz")}
        assert trades_of(root, mint(m), days) == trades[mint(m)], m


def test_status_text_and_idea_reloads():
    calls = []

    def loader(lab_dir, trade_feed):
        calls.append(1)
        return LiveTries("none", "Nothing has passed the bar yet", None)
    d = pathlib.Path(tempfile.mkdtemp())
    lab = d / "lab"
    lab.mkdir()
    store = Store(d / "v1", clock=Clock(T))
    runner = LiveRunner(store, d / "v1", lab, log=lambda m: None, tries_loader=loader)
    assert runner.status_text() == "not started"
    runner.start(background=False)
    runner.tick(T)
    assert runner.status_text(T).startswith("on (none: 0 live") and len(calls) == 1
    runner.tick(T + 10)
    assert len(calls) == 1                                          # unchanged live.json: not re-read
    (lab / "live.json").write_text("{}", encoding="utf-8")
    runner.tick(T + 20)
    assert len(calls) == 2                                          # the owner chose ideas: read again at once
    runner.tick(T + 20 + S.TRIES_RECHECK_S)
    assert len(calls) == 3                                          # and re-verified every few minutes


if __name__ == "__main__": run(globals())
