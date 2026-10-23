import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import sqlite3
import tempfile
from tests._t import run
from callpaper import config as C
from callpaper.engine import Engine
from callpaper.jupiter import NO_ROUTE, Jupiter, Limiter
from callpaper.posts import post_time, read_posts
from callpaper.rules import price_reason, time_reason
from callpaper.store import Store

T0 = 1792800000.0
SOL_USD = 200.0
SIZE = round(C.TRADE_USD / SOL_USD * C.LAMPORTS)            # $10 of SOL in lamports
COST = SIZE + C.FEE_LAMPORTS
START = round(C.START_USD / SOL_USD * C.LAMPORTS)


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


class FakeQuotes:
    """Jupiter stand-in: buy gives 1,000 coins per lamport; sell gives price[mint] lamports per 1,000 coins.
    fail = Jupiter unreachable (None); noroute = Jupiter answers "can't sell" (NO_ROUTE); gap = seconds between
    quotes the budget allows (needs clock)."""

    def __init__(self, clock=None, gap=0.0):
        self.price, self.calls, self.fail, self.noroute, self.budget = {}, [], set(), set(), True
        self.clock, self.gap, self.last = clock, gap, None

    def ready(self):
        if not self.budget:
            return False
        return self.last is None or self.clock is None or self.clock() - self.last >= self.gap

    def _answer(self, kind, mint, value):
        self.calls.append((kind, mint))
        self.last = self.clock() if self.clock else None
        if (kind, mint) in self.noroute:
            return NO_ROUTE
        return None if (kind, mint) in self.fail else value

    def buy(self, mint, lamports):
        return self._answer("buy", mint, lamports * 1000)

    def sell(self, mint, tokens):
        return self._answer("sell", mint, round(tokens / 1000 * self.price.get(mint, 1.0)))

    def sol_usd(self):
        return SOL_USD


def engine(clock=None, quotes=None, home=None):
    clock = clock or Clock()
    quotes = quotes or FakeQuotes()
    e = Engine(Store(home or tempfile.mkdtemp()), quotes, clock, log=lambda *a: None)
    e.start()
    return e, clock, quotes


def post(i, mint=None, at=T0):
    return {"message_id": f"m{i}", "mint": mint or f"COIN{i}", "posted": at}


def run_until(e, clock, t, dt=1.0, beat=False):
    while clock.t < t:
        clock.t += dt
        e.step()
        if beat:
            e.heartbeat()


def value_at(price):
    """What a trade is worth after its sell fee when the coin trades at `price` x the buy."""
    return round(SIZE * price) - C.FEE_LAMPORTS


# ---------------------------------------------------------------- the rules (RULES.md section 3)

def test_rule_a_stop_and_trail():
    assert price_reason("A", 0.70, 1.0) == "stop -30%"
    assert price_reason("A", 0.71, 1.2) is None
    assert price_reason("A", 1.40, 1.49) is None              # not armed before +50%
    assert price_reason("A", 1.40, 2.0) == "trail 30%"         # armed at 2.0: trail line 1.40
    assert price_reason("A", 1.41, 2.0) is None
    assert time_reason("A", 4 * 3600 - 1) is None and time_reason("A", 4 * 3600) == "held 4 h"


def test_rules_b_and_c():
    assert price_reason("B", 1.5, 1.5) == "take +50%" and price_reason("B", 0.7, 1.0) == "stop -30%"
    assert price_reason("B", 1.2, 3.0) is None                 # B has no trail
    assert time_reason("B", 3600) == "held 60 min" and time_reason("B", 3599) is None
    assert price_reason("C", 0.1, 9.0) is None and time_reason("C", 300) == "held 5 min"


# ---------------------------------------------------------------- buying (section 1)

def test_buy_waits_5s_then_quotes_and_books_cost_in_every_rule():
    e, clock, q = engine()
    assert e.size == SIZE and e.start_lamports == START
    e.offer_posts([post(1, at=T0)])
    clock.t = T0 + 4
    e.step()
    assert q.calls == []
    clock.t = T0 + 5
    e.step()
    assert q.calls == [("buy", "COIN1")]
    (t,) = e.open_trades()
    assert t["tokens"] == SIZE * 1000 and t["cost"] == COST and t["open"] == ["A", "B", "C"]
    for rule in C.RULES:
        assert e.books[rule].cash == START - COST and e.balance(rule) == START


def test_failed_buys_retry_then_the_post_is_missed_after_60s():
    e, clock, q = engine()
    q.fail.add(("buy", "COIN1"))
    q.noroute.add(("buy", "COIN2"))
    e.offer_posts([post(1, at=T0), post(2, at=T0)])
    run_until(e, clock, T0 + 61)
    assert 20 <= len(q.calls) <= 24                           # each retried every ~5 s from +5 s to +60 s
    assert e.open_trades() == [] and e.store.misses()["no quote within 60 s"] == 2


def test_late_posts_and_same_coin_are_not_bought():
    e, clock, q = engine()
    clock.t = T0 + 120
    e.offer_posts([post(1, at=T0)])                           # seen 2 minutes after the post
    e.step()
    assert q.calls == [] and e.store.misses()["seen too late"] == 1
    e.offer_posts([post(2, "SAME", at=clock.t)])
    run_until(e, clock, clock.t + 6)
    e.offer_posts([post(3, "SAME", at=clock.t)])
    run_until(e, clock, clock.t + 6)
    assert len(e.open_trades()) == 1 and e.store.misses()["already open"] == 1
    e.offer_posts([post(2, "SAME", at=clock.t)])              # the same post again: ignored, never counted twice
    assert e.store.misses()["already open"] == 1


def test_post_time_is_the_discord_message_time_never_earlier_than_the_record():
    ms = int((T0 + 1.2) * 1000)
    mid = str((ms - 1420070400000) << 22)                     # a Discord id made 1.2 s after the bot's record
    assert abs(post_time(mid, T0) - (T0 + 1.2)) < 0.002
    assert post_time(mid, T0 + 5) == T0 + 5                   # never earlier than the record
    assert post_time("not-a-number", T0) == T0


# ---------------------------------------------------------------- watching and selling (section 3)

def test_checks_every_60s_oldest_first_and_only_with_budget():
    e, clock, q = engine()
    e.offer_posts([post(1, at=T0), post(2, at=T0 + 1)])
    run_until(e, clock, T0 + 10)
    q.calls.clear()
    run_until(e, clock, T0 + 70)
    assert q.calls == [("sell", "COIN1"), ("sell", "COIN2")]
    q.budget = False
    run_until(e, clock, T0 + 200)
    assert len(q.calls) == 2


def test_a_trigger_fills_at_a_fresh_quote_3s_later():
    e, clock, q = engine()
    e.offer_posts([post(1, "X", at=T0)])
    run_until(e, clock, T0 + 6)
    q.price["X"] = 0.6                                         # -40% at the first check: A and B stop
    run_until(e, clock, T0 + 66)
    t = e.open_trades()[0]
    assert sorted(t["pending"]) == ["A", "B"] and t["open"] == ["A", "B", "C"]
    q.price["X"] = 0.5                                         # it fell further before the sale filled
    run_until(e, clock, T0 + 72)
    t = e.trade(t["id"])
    assert t["exits"]["A"][:2] == ["stop -30%", value_at(0.5)] and t["exits"]["B"][1] == value_at(0.5)
    assert t["open"] == ["C"]
    assert e.books["A"].cash == START - COST + value_at(0.5) and e.books["A"].closed == 1


def test_rule_c_sells_at_5_minutes_without_waiting_for_a_check():
    e, clock, q = engine()
    e.offer_posts([post(1, "Y", at=T0)])
    q.price["Y"] = 1.2
    run_until(e, clock, T0 + 5 + 300 + 3)
    t = e.open_trades()[0]
    assert t["exits"]["C"][0] == "held 5 min" and t["exits"]["C"][1] == value_at(1.2) and "C" not in t["open"]


def test_trail_uses_the_best_check_seen():
    e, clock, q = engine()
    e.offer_posts([post(1, "Z", at=T0)])
    run_until(e, clock, T0 + 6)
    for price, until in ((2.0, 70), (1.6, 130), (1.3, 190)):
        q.price["Z"] = price
        run_until(e, clock, T0 + until)
    t = e.trades()[0]
    assert t["exits"]["B"][0] == "take +50%"                   # B took +50% at the first check (2.0)
    assert t["exits"]["A"][0] == "trail 30%"                   # A: best ~2.0, then 1.3 < 0.7 x 2.0


def test_jupiter_saying_cant_sell_for_30_minutes_closes_at_zero():
    e, clock, q = engine()
    e.offer_posts([post(1, "DEAD", at=T0)])
    run_until(e, clock, T0 + 6)
    q.noroute.add(("sell", "DEAD"))
    run_until(e, clock, T0 + 1860, dt=5)
    assert e.trades()[0]["open"]                               # first "can't sell" at the +66 s check: not 30 min yet
    run_until(e, clock, T0 + 65 + 1800 + 10, dt=5)
    t = e.trades()[0]
    assert t["open"] == [] and all(t["exits"][r][1] == 0 and t["exits"][r][0] == "no route 30 min" for r in "AB")
    assert t["exits"]["C"][1] == 0                             # C's 5-minute sale never got a price either


def test_an_outage_never_closes_at_zero():
    e, clock, q = engine()
    e.offer_posts([post(1, "OUT", at=T0)])
    run_until(e, clock, T0 + 6)
    q.fail.add(("sell", "OUT"))                                # Jupiter / the network down for 2 hours
    run_until(e, clock, T0 + 2 * 3600, dt=5)
    t = e.trades()[0]
    assert t["exits"] == {} and sorted(t["pending"]) == ["B", "C"]   # B's 60 min and C's 5 min wait for a price
    q.fail.clear()
    q.price["OUT"] = 0.9
    run_until(e, clock, clock.t + 30, dt=5)
    t = e.trades()[0]
    assert t["exits"]["B"] == ["held 60 min", value_at(0.9), t["exits"]["B"][2]] and t["exits"]["C"][1] == value_at(0.9)
    assert "A" in t["open"]


def test_downtime_never_counts_toward_the_30_minutes():
    home = tempfile.mkdtemp()
    e, clock, q = engine(home=home)
    e.offer_posts([post(1, "D", at=T0), post(2, "OK", at=T0)])
    run_until(e, clock, T0 + 7)
    q.noroute.add(("sell", "D"))
    run_until(e, clock, T0 + 66 + 20 * 60, dt=5, beat=True)    # "can't sell" for ~20 min, heartbeats every step
    clock.t += 40 * 60                                         # the program is stopped for 40 minutes
    e2, _, _ = engine(clock=clock, quotes=q, home=home)
    e2.step()
    assert all(t["open"] for t in e2.trades())                 # nothing zeroed at the restart
    run_until(e2, clock, clock.t + 9 * 60, dt=5, beat=True)
    assert e2.trade(1)["open"]                                 # ~29 min of real "can't sell" so far
    run_until(e2, clock, clock.t + 3 * 60, dt=5, beat=True)
    assert e2.trade(1)["open"] == [] and e2.trade(1)["exits"]["A"][0] == "no route 30 min"
    assert "no route" not in str(e2.trade(2)["exits"])        # the healthy coin is untouched


def test_coins_that_cant_be_sold_dont_freeze_other_checks():
    clock = Clock()
    q = FakeQuotes(clock, gap=4.0)                             # a tight budget: one quote every 4 s
    e, _, _ = engine(clock=clock, quotes=q)
    e.offer_posts([post(i, f"BAD{i}", at=T0) for i in range(3)] + [post(9, "GOOD", at=T0)])
    run_until(e, clock, T0 + 30)
    for i in range(3):
        q.fail.add(("sell", f"BAD{i}"))                        # their 5-minute (C) sales keep failing
    seen = []
    while clock.t < T0 + 30 * 60:
        clock.t += 1
        n = len(q.calls)
        e.step()
        if len(q.calls) > n and q.calls[-1] == ("sell", "GOOD"):
            seen.append(clock.t)
    gaps = [b - a for a, b in zip(seen, seen[1:])]
    assert len(seen) >= 8 and max(gaps) <= 240, (len(seen), max(gaps or [0]))


# ---------------------------------------------------------------- money and the verdict (section 4)

def test_a_failed_below_90_percent_stops_new_buys_but_b_c_keep_records():
    e, clock, q = engine()
    e.books["A"].cash -= round(0.0999 * START)                 # as if earlier trades had lost $99.90
    e.offer_posts([post(1, "LOSS", at=T0)])
    run_until(e, clock, T0 + 6)
    q.price["LOSS"] = 0.75                                     # -$2.50 on this one: below $900
    run_until(e, clock, T0 + 66)
    assert e.verdict()[0] == "FAILED"
    e.offer_posts([post(2, at=clock.t)])
    run_until(e, clock, clock.t + 10)
    assert e.store.misses()["test over"] == 1 and len(e.trades()) == 1


def test_no_buy_in_the_same_step_as_a_verdict():
    e, clock, q = engine()
    e.books["A"].cash -= round(0.0995 * START)                 # $99.50 down: one dead coin breaks the line
    e.offer_posts([post(1, "GONE", at=T0)])
    run_until(e, clock, T0 + 6)
    q.noroute.add(("sell", "GONE"))
    run_until(e, clock, T0 + 65 + 1800 - 4)                    # the no-route close is ~4 s away
    e.offer_posts([post(2, "NEW", at=clock.t - 1)])           # a buy falls due in the same step as the close
    run_until(e, clock, clock.t + 10)
    assert e.verdict()[0] == "FAILED" and ("buy", "NEW") not in q.calls and e.store.misses()["test over"] == 1


def test_judged_at_the_300th_close():
    e, clock, q = engine()
    e.books["A"].closed = 299
    e.books["A"].cash += 5 * C.LAMPORTS // 200                 # +$5 already made
    e.offer_posts([post(1, "W", at=T0)])
    q.price["W"] = 1.0
    run_until(e, clock, T0 + 6)
    run_until(e, clock, T0 + 4 * 3600 + 10, dt=30)
    assert e.books["A"].closed == 300 and e.verdict()[0] == "PASSED"
    e2, clock2, q2 = engine()
    e2.books["A"].closed = 299
    e2.offer_posts([post(1, "W", at=T0)])
    q2.price["W"] = 0.95                                       # ends a little below $1,000
    run_until(e2, clock2, T0 + 6)
    run_until(e2, clock2, T0 + 4 * 3600 + 10, dt=30)
    assert e2.verdict()[0] == "NOT PASSED (no profit)"


def test_no_cash_skips_the_buy():
    e, clock, q = engine()
    e.books["A"].cash = COST - 1
    e.offer_posts([post(1, at=T0)])
    run_until(e, clock, T0 + 6)
    assert e.store.misses()["no cash"] == 1 and e.open_trades() == []


def test_restart_rebuilds_trades_and_books_and_never_rebuys():
    home = tempfile.mkdtemp()
    e, clock, q = engine(home=home)
    e.offer_posts([post(1, "R", at=T0)])
    q.price["R"] = 1.2
    run_until(e, clock, T0 + 5 + 300 + 4)                       # C closed, A/B open
    e2, _, q2 = engine(clock=clock, quotes=q, home=home)
    assert e2.size == e.size and e2.start_lamports == e.start_lamports
    assert [t["id"] for t in e2.open_trades()] == [t["id"] for t in e.open_trades()]
    for rule in C.RULES:
        assert e2.books[rule].cash == e.books[rule].cash and e2.books[rule].closed == e.books[rule].closed
    n = len(q.calls)
    e2.offer_posts([post(1, "R", at=T0)])
    e2.step()
    assert ("buy", "R") not in q.calls[n:]


def test_a_restart_rechecks_the_money_line():
    home = tempfile.mkdtemp()
    e, clock, q = engine(home=home)
    e.offer_posts([post(1, "K", at=T0)])
    run_until(e, clock, T0 + 6)
    t = e.trades()[0]
    t["last_value"] = 0                                        # saved by a check, then a hard kill before the verdict
    t["cost"] = START                                          # (a trade that size puts A far below $900)
    e.store.save_trade(t)
    e2, _, _ = engine(clock=clock, quotes=q, home=home)
    assert e2.verdict()[0] == "FAILED"


def test_status_in_dollars_at_the_start_price():
    e, clock, q = engine()
    s = e.status()
    assert s["verdict"] == "running" and s["sol_usd"] == SOL_USD and abs(s["rules"]["A"]["balance_usd"] - 1000) < 0.01
    assert s["paper_only"] is True


def test_paper_db_waits_for_readers_instead_of_crashing():
    s = Store(tempfile.mkdtemp())
    assert s.db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


# ---------------------------------------------------------------- Jupiter client + limiter

class Resp:
    def __init__(self, status, body, headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class Session:
    def __init__(self, responses):
        self.responses, self.params = list(responses), []

    def get(self, url, params=None, timeout=None):
        self.params.append(params)
        return self.responses.pop(0)


def test_jupiter_tells_cant_sell_apart_from_unavailable():
    clock = Clock()
    s = Session([Resp(200, {"outAmount": "12345"}),
                 Resp(400, {"error": "The token X is not tradable", "errorCode": "TOKEN_NOT_TRADABLE"}),
                 Resp(200, {"outAmount": "0"}),
                 Resp(400, {"error": "bad request"}), Resp(503, {}), Resp(200, ValueError("x")),
                 Resp(429, {}, {"x-ratelimit-reset": str(int(T0 + 9))}), Resp(200, {"outAmount": "2000000"})])
    j = Jupiter(session=s, limiter=Limiter(60, 10, clock), clock=clock, log=lambda *a: None)
    assert j.buy("M", 5) == 12345
    assert s.params[0]["inputMint"] == C.SOL_MINT and s.params[0]["outputMint"] == "M" and s.params[0]["amount"] == 5
    assert j.sell("M", 7) == NO_ROUTE and j.sell("M", 7) == NO_ROUTE          # Jupiter's "can't sell" answers
    assert j.sell("M", 7) is None and j.sell("M", 7) is None and j.sell("M", 7) is None   # unavailable, not "can't"
    assert j.sell("M", 7) is None and not j.ready()             # 429: no calls until its reset time
    clock.t = T0 + 9
    assert j.ready()
    assert j.sol_usd() == 2.0 and s.params[-1]["outputMint"] == C.USDC_MINT


def test_limiter_keeps_16_a_minute_and_3_per_10_seconds():
    clock = Clock()
    lim = Limiter(16, 3, clock)
    taken = []
    for _ in range(1800):                                      # three minutes in 0.1 s steps, always asking
        if lim.ready():
            lim.take()
            taken.append(clock.t)
        clock.t += 0.1
    for t in taken:
        assert sum(1 for x in taken if t <= x < t + 60) <= 16
        assert sum(1 for x in taken if t <= x < t + 10) <= 3
    assert len(taken) >= 46                                     # ... and it does use the budget


# ---------------------------------------------------------------- reading the bot's posts

def test_read_posts_live_channel_since_only():
    d = pathlib.Path(tempfile.mkdtemp()) / "state.db"
    db = sqlite3.connect(d)
    db.execute("CREATE TABLE tracked(message_id TEXT PRIMARY KEY, mint TEXT, channel TEXT, posted REAL, ref_px REAL, "
               "ref_mc REAL, score INTEGER, band TEXT)")
    late = str((int((T0 + 3) * 1000) - 1420070400000) << 22)  # Discord published it 2 s after the bot's record
    db.executemany("INSERT INTO tracked(message_id, mint, channel, posted) VALUES(?,?,?,?)",
                   [("a", "M1", C.LIVE_CHANNEL, T0 - 10), (late, "M2", C.LIVE_CHANNEL, T0 + 1),
                    ("c", "M3", "999", T0 + 2)])
    db.commit()
    db.close()
    got = read_posts(d, C.LIVE_CHANNEL, T0)
    assert [p["mint"] for p in got] == ["M2"] and abs(got[0]["posted"] - (T0 + 3)) < 0.002
    assert read_posts(pathlib.Path(tempfile.mkdtemp()) / "missing.db", C.LIVE_CHANNEL, T0) is None


def test_refuses_to_run_on_windows():
    from callpaper import __main__ as m
    try:
        m.refuse_on_laptop("win32")
        raised = False
    except SystemExit:
        raised = True
    assert raised
    m.refuse_on_laptop("linux")


run(globals())
