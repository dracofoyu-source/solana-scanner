import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from tests._t import run
from tracker.limiter import TokenBucket


class Clock:
    def __init__(self): self.t = 1000.0
    def now(self): return self.t
    def sleep(self, s): self.t += s


def test_burst_then_steady_rate():
    c = Clock(); b = TokenBucket(20, 3, clock=c.now, sleep=c.sleep)
    for _ in range(3): b.wait()
    assert c.t == 1000.0              # burst is free
    b.wait()
    assert abs(c.t - 1003.0) < 1e-6   # 20/min -> one token every 3 s


def test_block_for_delays_next_call():
    c = Clock(); b = TokenBucket(20, 3, clock=c.now, sleep=c.sleep)
    b.block_for(62)
    b.wait()
    assert c.t >= 1062.0



def test_try_take_never_sleeps():
    c = Clock(); b = TokenBucket(20, 1, clock=c.now, sleep=c.sleep)
    assert b.try_take() is True
    assert b.try_take() is False and c.t == 1000.0     # empty: answers at once instead of waiting
    c.t += 3.0
    assert b.try_take() is True
    b.block_for(62)
    assert b.try_take() is False


if __name__ == "__main__": run(globals())
