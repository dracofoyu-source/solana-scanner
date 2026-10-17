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


def busy_recorder(b, c, seconds):
    """A waiting caller that always has work (the snapshotter after a restart): takes every token it can."""
    n, end = 0, c.t + seconds
    while c.t < end:
        b.wait(); n += 1
    return n


def test_a_busy_recorder_starves_on_demand_calls_without_an_allowance():
    c = Clock(); b = TokenBucket(15, 2, clock=c.now, sleep=c.sleep)
    busy_recorder(b, c, 120)
    assert b.try_take() is False                       # the old way: the Running-now list never finds a free token


def test_on_demand_allowance_survives_a_busy_recorder():
    c = Clock(); b = TokenBucket(15, 2, clock=c.now, sleep=c.sleep, on_demand_per_min=3, on_demand_burst=2)
    busy_recorder(b, c, 120)
    assert b.try_take() is True and b.try_take() is True     # both of the list's calls (2 batches of 30)
    assert b.try_take() is False                             # ...and no more than its allowance
    busy_recorder(b, c, 40)                                  # 3/min: both calls are back well within a minute
    assert b.try_take() is True and b.try_take() is True


def test_on_demand_calls_never_take_the_recorders_tokens():
    c = Clock(); b = TokenBucket(15, 2, clock=c.now, sleep=c.sleep, on_demand_per_min=3, on_demand_burst=2)
    assert b.try_take() is True and b.try_take() is True
    b.wait(); b.wait()
    assert c.t == 1000.0                               # the recorder still had its whole burst
    c.t += 30.0                                        # its own pool is full again (2 tokens), the allowance only 1.5
    assert b.try_take() is True and b.try_take() is False    # never borrows from the recorder's full pool


def test_the_recorder_keeps_its_full_rate_while_the_list_is_used():
    c = Clock(); b = TokenBucket(15, 2, clock=c.now, sleep=c.sleep, on_demand_per_min=3, on_demand_burst=2)
    took, listed = 0, 0
    for _ in range(10):                                # 10 minutes: the list refreshes once a minute (2 calls)
        listed += b.try_take() + b.try_take()
        took += busy_recorder(b, c, 60)
    assert listed == 20                                # every refresh got both calls
    assert 150 <= took <= 152                          # 15/min (+ its burst), exactly as if the list didn't exist


def test_a_429_pauses_the_on_demand_allowance_too():
    c = Clock(); b = TokenBucket(15, 2, clock=c.now, sleep=c.sleep, on_demand_per_min=3, on_demand_burst=2)
    b.block_for(62)
    assert b.try_take() is False                       # DexScreener said "slow down": nobody calls it
    c.t += 62.0
    assert b.try_take() is False                       # after the pause both pools start empty...
    c.t += 20.0
    assert b.try_take() is True                        # ...and refill (3/min: one call per 20 s)


if __name__ == "__main__": run(globals())
