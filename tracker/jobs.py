"""Priority queue of pump.fun jobs (grading before trades before backfill) + the single worker that runs them."""
import collections
import heapq
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional


@dataclass(order=True)
class Job:
    priority: int
    due: float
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
                        if job.on_drop:
                            job.on_drop()
                        continue
                    return job
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self.cv.wait(left)

    def qsize(self):
        with self.cv:
            return len(self.heap)


class Worker(threading.Thread):
    def __init__(self, queue, log=print):
        super().__init__(daemon=True, name="pump-worker")
        self.queue, self.log = queue, log
        self.stop = threading.Event()
        self.done = collections.Counter()

    def run(self):
        while not self.stop.is_set():
            job = self.queue.get(1.0)
            if job is None:
                continue
            try:
                job.fn()
                self.done[job.kind] += 1
            except Exception as e:  # noqa: BLE001 -- one bad coin must not stop the worker
                self.log(f"job {job.kind} error {type(e).__name__}: {str(e)[:200]}")
