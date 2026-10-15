import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from tests._t import run
from tracker.jobs import Job, JobQueue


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


if __name__ == "__main__": run(globals())
