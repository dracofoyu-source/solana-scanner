"""Priority queue of pump.fun jobs + the worker that runs one queue (since 30 Oct the tracker has two: trade downloads;
grades and audits)."""
import collections
import heapq
import threading
import time
import traceback
from dataclasses import dataclass, field
from typing import Callable, Optional


@dataclass(order=True)
class Job:
    priority: int
    order: float          # smaller runs first within a priority (grades: due time; trades: see Tracker._order)
    seq: int
    kind: str = field(compare=False)
    fn: Callable[[], None] = field(compare=False)
    deadline: Optional[float] = field(default=None, compare=False)
    on_drop: Optional[Callable[[], None]] = field(default=None, compare=False)


class JobQueue:
    def __init__(self, clock=time.time):
        self.clock = clock
        self.heap = []
        self.cv = threading.Condition()
        self.dropped = collections.Counter()
        self.drop_errors = 0

    def put(self, job):
        with self.cv:
            heapq.heappush(self.heap, job)
            self.cv.notify()

    def get(self, timeout):
        """Best job that hasn't missed its deadline, or None after `timeout` seconds with nothing to do."""
        end = time.monotonic() + timeout
        with self.cv:
            while True:
                while self.heap:
                    job = heapq.heappop(self.heap)
                    if job.deadline is not None and job.deadline < self.clock():
                        self.dropped[job.kind] += 1
                        self._drop(job)
                        continue
                    return job
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self.cv.wait(left)

    def _drop(self, job):
        try:
            if job.on_drop:
                job.on_drop()
        except Exception:  # noqa: BLE001 -- bookkeeping must never take the worker down
            self.drop_errors += 1

    def qsize(self):
        with self.cv:
            return len(self.heap)


class Worker(threading.Thread):
    def __init__(self, queue, log=print, name="pump-worker"):
        super().__init__(daemon=True, name=name)
        self.queue, self.log = queue, log
        self.stop = threading.Event()
        self.done = collections.Counter()
        self.crashed = collections.Counter()

    def run(self):
        while not self.stop.is_set():
            try:
                job = self.queue.get(1.0)
            except Exception as e:  # noqa: BLE001
                self.log(f"job queue error {type(e).__name__}: {str(e)[:200]}")
                continue
            if job is None:
                continue
            try:
                job.fn()
                self.done[job.kind] += 1
            except Exception as e:  # noqa: BLE001 -- one bad coin must not stop the worker
                where = traceback.extract_tb(e.__traceback__)[-1]
                args = [a for a in getattr(job.fn, "args", ()) if isinstance(a, (str, int, float))]
                self.log(f"job {job.kind} {args} error {type(e).__name__}: {str(e)[:200]} "
                         f"at {where.filename.rsplit(chr(92), 1)[-1]}:{where.lineno}")
                self.crashed[job.kind] += 1
                self.queue._drop(job)             # don't leave its checkpoint "queued" forever
