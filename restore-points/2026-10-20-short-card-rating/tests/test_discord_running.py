import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import tempfile
from tests._t import run
from discord_bot.running import RunningQueue
from discord_bot.state import State

T = 1_800_000_000.0


def coin(i):
    return {"mint": f"MINT{i:040d}"[:44], "symbol": f"C{i}", "name": f"Coin {i}", "age_min": 20, "mc": 20000,
            "change_h1": 150, "change_m5": 5, "vol_h1": 5000, "graduated": False}


def fresh():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    path = pathlib.Path(d.name) / "state.db"
    return d, path, State(path)


def test_once_per_day():
    d, path, st = fresh()
    q = RunningQueue(st)
    q.offer([coin(1)], T)
    c = q.next_due(T)
    assert c["mint"] == coin(1)["mint"]
    q.accepted(c["mint"], T)
    q.offer([coin(1)], T + 3600)
    assert q.next_due(T + 3600 + 200) is None                       # posted an hour ago: not again today
    q.offer([coin(1)], T + 25 * 3600)
    assert q.next_due(T + 25 * 3600)["mint"] == coin(1)["mint"]     # 25 h later it may come back


def test_spacing_and_order():
    d, path, st = fresh()
    q = RunningQueue(st)
    q.offer([coin(1), coin(2), coin(3)], T)
    first = q.next_due(T)
    q.accepted(first["mint"], T)
    assert first["mint"] == coin(1)["mint"] and q.next_due(T + 60) is None
    assert q.next_due(T + 120)["mint"] == coin(2)["mint"]
    q.offer([coin(2), coin(3)], T + 130)                             # already queued: not queued twice
    assert len(q) == 2


def test_stale_dropped():
    d, path, st = fresh()
    q = RunningQueue(st)
    q.offer([coin(0)], T)
    q.accepted(q.next_due(T)["mint"], T)
    q.offer([coin(i) for i in range(1, 11)], T)                      # 10 more wait behind the 2-minute spacing
    assert q.next_due(T + 901) is None and len(q) == 0               # all older than 15 minutes: dropped, not posted


def test_restart_never_reposts():
    d, path, st = fresh()
    q = RunningQueue(st)
    q.offer([coin(1), coin(2)], T)
    q.accepted(q.next_due(T)["mint"], T)
    rej = q.next_due(T + 120)
    q.rejected(rej["mint"], T + 120)                                 # Discord refused it
    assert q.next_due(T + 240)["mint"] == coin(2)["mint"]            # back at the front, tried again
    st.close()
    st2 = State(path)                                                # restart
    q2 = RunningQueue(st2)
    q2.offer([coin(1), coin(2)], T + 300)
    assert q2.next_due(T + 300)["mint"] == coin(2)["mint"]           # coin 1 was accepted before the restart
    assert st2.posted_since(coin(1)["mint"], T - 1) and not st2.posted_since(coin(2)["mint"], T - 1)
    st2.close()


if __name__ == "__main__": run(globals())
