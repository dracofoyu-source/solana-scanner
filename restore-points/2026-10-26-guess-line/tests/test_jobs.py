import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from tests._t import run
import functools
import time
from tracker.jobs import Job, JobQueue, Worker


def job(prio, due, seq, kind, deadline=None, log=None):
    return Job(prio, due, seq, kind=kind, fn=lambda: None, deadline=deadline,
               on_drop=(lambda: log.append(kind)) if log is not None else None)


def test_jobs_priority_then_due():
    q = JobQueue(clock=lambda: 50.0)
    q.put(job(1, 5, 1, "trades")); q.put(job(0, 9, 2, "grade1m")); q.put(job(2, 1, 3, "grade5m"))
    assert [q.get(0).kind for _ in range(3)] == ["grade1m", "trades", "grade5m"]
    assert q.get(0) is None


def test_jobs_expired_dropped():
    dropped = []
    q = JobQueue(clock=lambda: 101.0)
    q.put(job(1, 5, 1, "trades", deadline=100.0, log=dropped))
    q.put(job(2, 6, 2, "grade5m"))
    assert q.get(0).kind == "grade5m"
    assert q.dropped["trades"] == 1 and dropped == ["trades"]
    assert q.qsize() == 0



def test_worker_crash_drops_checkpoint_and_names_the_coin():
    logs, dropped = [], []
    def boom(store, http, mint, age): raise OverflowError("too big")
    q = JobQueue()
    q.put(Job(1, 0, 1, kind="trades", fn=functools.partial(boom, None, None, "MINT123", 2),
              on_drop=lambda: dropped.append(1)))
    w = Worker(q, log=logs.append)
    w.start()
    for _ in range(50):
        if dropped: break
        time.sleep(0.05)
    w.stop.set(); w.join(2)
    assert dropped == [1]
    assert any("OverflowError" in l and "MINT123" in l for l in logs)



def test_on_drop_error_does_not_kill_worker():
    ran = []
    def bad_drop(): raise RuntimeError("db closed")
    q = JobQueue(clock=lambda: 101.0)
    q.put(Job(1, 0, 1, kind="trades", fn=lambda: None, deadline=100.0, on_drop=bad_drop))   # expired
    q.put(Job(2, 0, 2, kind="grade5m", fn=lambda: ran.append(1)))
    w = Worker(q, log=lambda *a: None)
    w.start()
    for _ in range(50):
        if ran: break
        time.sleep(0.05)
    alive = w.is_alive()
    w.stop.set(); w.join(2)
    assert ran == [1] and alive


if __name__ == "__main__": run(globals())
