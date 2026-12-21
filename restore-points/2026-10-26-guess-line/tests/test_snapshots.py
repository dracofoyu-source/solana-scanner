import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import tempfile
from tests._t import run
from tracker.feed import schedule_coin
from tracker.snapshots import Snapshotter, apply_snapshot, pick_batch
from tracker.store import Store


def mk():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    s = Store(pathlib.Path(d.name))
    s.add_coin({"mint": "m", "created": 0.0})
    return d, s


def pair(mc, m5=0, h1=0, addr="P1"):
    return {"dex": "pumpfun", "pair": addr, "mc": mc, "fdv": mc,
            "tx": {"m5": {"buys": m5, "sells": 0}, "h1": {"buys": h1, "sells": 0}}}


class FakeHttp:
    def __init__(self, answer): self.answer, self.urls = answer, []
    def get_json(self, url, params=None, timeout=20):
        self.urls.append(url)
        return self.answer


def states(s, kind="dex"):
    return dict(s.db.execute("SELECT age_min, state FROM checkpoints WHERE kind=?", (kind,)).fetchall())


def test_pick_batch():
    assert pick_batch(30, None, 0) is True
    assert pick_batch(5, 100.0, 115.0) is False
    assert pick_batch(5, 100.0, 120.0) is True
    assert pick_batch(0, None, 5) is False


def test_x2_seen_sequence():
    d, s = mk()
    for mc in (3000, 2500, 5100):
        apply_snapshot(s, "m", 1, [pair(mc)], 10.0)
    assert s.coin("m")["x2_seen"] == 1
    s.close()
    d, s = mk()
    for mc in (3000, 2500, 4900):
        apply_snapshot(s, "m", 1, [pair(mc)], 10.0)
    assert s.coin("m")["x2_seen"] == 0 and s.coin("m")["snap_lo_mc"] == 2500
    s.close()


def test_counts_and_pairs():
    d, s = mk()
    apply_snapshot(s, "m", 5, [pair(3000, m5=7, h1=9, addr="P1"), pair(2000, m5=4, h1=1, addr="P2")], 42.0)
    c = s.coin("m")
    assert (c["last_m5"], c["last_h1"], c["last_snap"]) == (11, 10, 42.0)
    assert s.db.execute("SELECT COUNT(*) FROM pairs WHERE mint='m'").fetchone()[0] == 2
    s.close()


def test_dead_at_60_skips_later():
    d, s = mk()
    schedule_coin(s, {"mint": "m", "created": 0.0}, kinds=("dex",))
    apply_snapshot(s, "m", 60, [pair(3000, h1=3)], 3600.0)
    assert s.coin("m")["dead"] == 1
    st = states(s)
    assert all(st[a] == 3 for a in (120, 240, 480, 1440)) and st[60] == 0
    s.close()


def test_overdue_after_sleep_stale_rows_dropped_without_calls():
    d, s = mk()
    for i in range(2000):
        s.schedule(f"c{i}", "dex", 1, 100.0)       # "1-minute" snapshots that are 8 h late: meaningless now
    h = FakeHttp((200, []))
    Snapshotter(s, h, log=lambda *a: None).step(100.0 + 8 * 3600)
    assert h.urls == []
    assert s.db.execute("SELECT COUNT(*) FROM checkpoints WHERE state=4").fetchone()[0] == 2000
    s.close()


def test_overdue_after_sleep_is_batched_not_burst():
    d, s = mk()
    for i in range(2000):
        s.schedule(f"c{i}", "dex", 1440, 100.0)    # 24 h snapshots 8 h late: still worth taking
    now = 100.0 + 8 * 3600
    h = FakeHttp((0, None))                      # network down / error
    sn = Snapshotter(s, h, log=lambda *a: None)
    for _ in range(5):
        sn.step(now)
    assert len(h.urls) == 5
    assert all(len(u.rsplit("/", 1)[1].split(",")) <= 30 for u in h.urls)
    n4 = s.db.execute("SELECT COUNT(*) FROM checkpoints WHERE state=4").fetchone()[0]
    n1 = s.db.execute("SELECT COUNT(*) FROM checkpoints WHERE state=1").fetchone()[0]
    assert n4 == 150 and n1 == 0
    s.close()


def test_stale_dex_rows_dropped():
    d, s = mk()
    s.schedule("a", "dex", 1, 100.0)                # 15 min late for a 1-min snapshot: dropped
    s.schedule("b", "dex", 1440, 100.0)             # 15 min late for a 24 h snapshot: fine
    Snapshotter(s, FakeHttp((200, [])), log=lambda *a: None).step(1000.0)
    st = dict(s.db.execute("SELECT mint, state FROM checkpoints").fetchall())
    assert st == {"a": 4, "b": 2}
    s.close()


def test_backlog_newest_first():
    d, s = mk()
    for i in range(40):
        s.schedule(f"c{i:02d}", "dex", 1440, 1000.0 + i)
    h = FakeHttp((200, []))
    Snapshotter(s, h, log=lambda *a: None).step(1100.0)
    got = set(h.urls[0].rsplit("/", 1)[1].split(","))
    assert got == {f"c{i:02d}" for i in range(10, 40)}
    s.close()


def test_one_snapshot_per_mint_per_batch():
    d, s = mk()
    s.schedule("m", "dex", 480, 1000.0)
    s.schedule("m", "dex", 1440, 1010.0)
    h = FakeHttp((200, []))
    Snapshotter(s, h, log=lambda *a: None).step(1100.0)
    assert h.urls[0].rsplit("/", 1)[1] == "m"
    assert dict(s.db.execute("SELECT age_min, state FROM checkpoints").fetchall()) == {480: 3, 1440: 2}
    s.close()


def test_success_writes_rows_and_finishes():
    d, s = mk()
    s.schedule("m", "dex", 3, 100.0)
    h = FakeHttp((200, [{"baseToken": {"address": "m"}, "dexId": "pumpfun", "pairAddress": "P", "marketCap": 3000,
                         "txns": {"m5": {"buys": 2, "sells": 1}, "h1": {"buys": 2, "sells": 1}}}]))
    Snapshotter(s, h, log=lambda *a: None).step(200.0)
    assert states(s) == {3: 2}
    assert s.coin("m")["last_m5"] == 3
    s.close()



def test_peak_m5_kept():
    d, s = mk()
    apply_snapshot(s, "m", 3, [pair(3000, m5=40)], 180.0)
    apply_snapshot(s, "m", 10, [pair(2000, m5=3)], 600.0)
    c = s.coin("m")
    assert (c["last_m5"], c["peak_m5"]) == (3, 40)
    s.close()



def test_snapshot_counter():
    d, s = mk()
    apply_snapshot(s, "m", 1, [pair(3000, m5=4)], 60.0)
    apply_snapshot(s, "m", 3, [], 180.0)                       # an empty answer is still a snapshot taken
    assert s.coin("m")["snaps"] == 2
    s.close()


def test_ten_minute_snapshot_kept_for_the_download_decision():
    """Owner 20 Oct: a late 10-minute trade job must not read the 15-minute snapshot. The 10-minute one is kept in
    m5_at10 / peak_at10; later snapshots move last_m5 / peak_m5 only."""
    d, s = mk()
    apply_snapshot(s, "m", 3, [pair(3000, m5=40)], 180.0)
    apply_snapshot(s, "m", 5, [pair(3000, m5=20)], 300.0)
    assert (s.coin("m")["m5_at10"], s.coin("m")["peak_at10"]) == (None, None)   # earlier ages don't set it
    apply_snapshot(s, "m", 10, [pair(2000, m5=12)], 600.0)
    apply_snapshot(s, "m", 15, [pair(9000, m5=55)], 900.0)
    apply_snapshot(s, "m", 30, [pair(9000, m5=2)], 1800.0)
    c = s.coin("m")
    assert (c["m5_at10"], c["peak_at10"]) == (12, 40)
    assert (c["last_m5"], c["peak_m5"]) == (2, 55)
    s.close()


def test_ten_minute_snapshot_kept_through_the_snapshotter():
    d, s = mk()
    s.schedule("m", "dex", 10, 600.0)                       # the database keeps ages as REAL (10.0)
    h = FakeHttp((200, [{"baseToken": {"address": "m"}, "dexId": "pumpfun", "pairAddress": "P", "marketCap": 3000,
                         "txns": {"m5": {"buys": 30, "sells": 5}, "h1": {"buys": 40, "sells": 9}}}]))
    Snapshotter(s, h, log=lambda *a: None).step(625.0)
    assert (s.coin("m")["m5_at10"], s.coin("m")["peak_at10"]) == (35, 35)
    s.close()


if __name__ == "__main__": run(globals())
