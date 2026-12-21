import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import tempfile
import requests
from tests._t import run
from tests.test_xfeed import Resp, Session
from tracker.config import SMART_BACKOFF_S, SMART_EVERY_S, SMART_RETRY_S, SMART_URL
from tracker.dataset import _files, _read
from tracker.store import Store
from tracker.smartfeed import PARAMS, SmartFeed, row_of
from tracker.xfeed import HEADERS

T = 1792285500.0
MINT = "5PiiAkuNhsNTqcZHyhuEp2DP8cjWp6E6ju6cNYXxpump"


def trade(i, side="buy", coin=MINT, **kw):
    x = {"transaction_hash": f"tx{i}", "maker": f"W{i}", "side": side, "amount_usd": 120.5, "quote_amount": 1.15,
         "base_amount": 2500000.0, "token_amount": 2500000.0, "price": 4.6e-7, "price_usd": 4.82e-5,
         "timestamp": int(T - 10 + i), "is_open_or_close": 1, "base_address": coin, "balance": 0, "buy_cost_usd": 0,
         "base_token": {"symbol": "STONK", "launchpad": "pump", "total_supply": 1e9, "logo": "x"},
         "maker_info": {"tags": ["smart_degen", "axiom"], "name": "w", "twitter_username": "tw", "avatar": ""}}
    x.update(kw)
    return x


def page(*trades):
    return Resp(body={"code": 0, "message": "success", "data": {"list": list(trades)}})


def mk(*answers, clock=lambda: T):
    d = pathlib.Path(tempfile.mkdtemp())
    store = Store(d, clock=clock)
    logs = []
    return d, store, logs, SmartFeed(store, session=Session(*answers), log=logs.append, clock=clock, data_dir=d)


def saved(d, store):
    store.flush()
    return [r for p in _files(d, "smartbuys") for r in _read(p)]


def gaps(store):
    return [tuple(r) for r in store.db.execute("SELECT start, end, reason FROM gaps ORDER BY start")]


def test_row_of_keeps_the_trade():
    r = row_of(trade(1), T)
    assert r == {"mint": MINT, "ts": T - 9, "seen": T, "side": "buy", "usd": 120.5, "quote": 1.15,
                 "tokens": 2500000.0, "price_usd": 4.82e-5, "wallet": "W1", "tags": ["smart_degen", "axiom"],
                 "launchpad": "pump", "open_close": 1, "legs": 1, "tx": "tx1"}
    assert row_of(trade(2, base_address=""), T) is None
    odd = row_of(trade(3, timestamp="soon", maker_info=None, base_token="x", amount_usd=None, is_open_or_close="1"), T)
    assert odd["ts"] is None and odd["tags"] == [] and odd["launchpad"] is None and odd["usd"] is None
    assert odd["open_close"] is None
    assert row_of(trade(4, maker_info={"tags": "smart"}), T)["tags"] == []


def test_the_quote_is_saved_raw_never_as_a_sol_amount():
    # 18 Oct: ~1 in 10 single-leg trades was not quoted in SOL, and the answer doesn't say which token it was
    usdc = row_of(trade(1, amount_usd=155.0, quote_amount=155.0), T)
    other = row_of(trade(2, amount_usd=155.0, quote_amount=133816.0), T)
    assert usdc["legs"] == other["legs"] == 1 and "sol" not in usdc and "sol" not in other
    assert (usdc["quote"], usdc["usd"]) == (155.0, 155.0) and (other["quote"], other["usd"]) == (133816.0, 155.0)


def test_one_swap_in_several_legs_keeps_every_leg_and_counts_them():
    # USD -> SOL -> PUMP -> coin in one transaction: same tx, wallet and side, a different coin per leg
    legs = [trade(1, coin="So11111111111111111111111111111111111111112", quote_amount=304.5),
            trade(1, coin="pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn", quote_amount=2.91),
            trade(1, quote_amount=71725.4)]
    split = [trade(5, base_amount=100.0), trade(5, base_amount=250.5)]      # one coin bought twice in one transaction
    d, store, logs, x = mk(page(*legs, trade(2), *split), page(*split, *legs))
    assert x.step(T) is True and x.step(T + 15) is True
    rows = saved(d, store)
    assert [r["legs"] for r in rows] == [3, 3, 3, 1, 2, 2] and rows[2]["mint"] == MINT
    assert [r["tokens"] for r in rows[4:]] == [100.0, 250.5] and x.stats["saved"] == 6


def test_saves_new_trades_once_and_skips_ones_without_a_coin():
    page1 = [trade(3), trade(2, base_address=None), trade(1)]
    page2 = [trade(4), trade(3, side="sell")] + page1          # a sell in the same transaction is its own trade
    d, store, logs, x = mk(page(*page1), page(*page2))
    assert x.step(T) is True and x.step(T + 15) is True
    rows = saved(d, store)
    assert sorted((r["tx"], r["side"]) for r in rows) == [("tx1", "buy"), ("tx3", "buy"), ("tx3", "sell"),
                                                          ("tx4", "buy")]
    assert x.stats == {"polls": 2, "saved": 4, "skipped": 0, "full_pages": 0, "errors": 0}   # no coin: no key
    url, params = x.session.asked[0]
    assert url == SMART_URL and params == PARAMS and ("limit", "100") in params


def test_a_page_of_only_new_trades_is_counted_and_its_window_saved_as_a_gap():
    now = [T]
    d, store, logs, x = mk(page(trade(1)), page(trade(3), trade(2)), page(trade(9, timestamp=int(T + 100)),
                                                                           trade(8, timestamp=int(T + 90))),
                           clock=lambda: now[0])
    for t in (T, T + 15, T + 120):
        now[0] = t
        x.step(t)
    assert x.stats["full_pages"] == 2                         # the first page is always all new: not counted
    assert gaps(store) == [(T + 15, T + 90, "smart")]        # page 2's trades are older than T: no window there


def test_blind_windows_go_into_the_gaps_table():
    now = [T]
    d, store, logs, x = mk(page(trade(1)), Resp(500), requests.Timeout("slow"), page(trade(2), trade(1)),
                           clock=lambda: now[0])
    for t in (T, T + 15, T + 45, T + 75):
        now[0] = t
        x.step(t)
    assert gaps(store) == [(T, T + 75, "smart")]


def test_seen_is_when_the_answer_arrived():
    now = [T]

    class Slow(Session):
        def get(self, *a, **k):
            now[0] += 4                                       # the request took 4 s
            return super().get(*a, **k)
    d = pathlib.Path(tempfile.mkdtemp())
    store = Store(d, clock=lambda: now[0])
    x = SmartFeed(store, session=Slow(page(trade(1))), log=lambda m: None, clock=lambda: now[0])
    x.step(T)
    assert saved(d, store)[0]["seen"] == T + 4


def test_a_broken_character_never_breaks_the_shared_save():
    odd = trade(1, maker_info={"tags": ["smart\ud83d"]}, side="buy")
    d, store, logs, x = mk(page(odd))
    store.append("snapshots", {"mint": "M", "ts": T}, T)      # other data waiting in the same buffer
    x.step(T)
    rows = saved(d, store)
    assert rows[0]["tags"][0].startswith("smart") and len([r for p in _files(d, "snapshots") for r in _read(p)]) == 1


def test_a_bad_saved_file_never_keeps_the_tracker_from_starting():
    import tracker.gmgnfeed as gf
    d = pathlib.Path(tempfile.mkdtemp())
    store = Store(d, clock=lambda: T)
    logs = []
    real = gf._files
    gf._files = lambda *a, **k: (_ for _ in ()).throw(OSError("disk"))
    try:
        x = SmartFeed(store, session=Session(), log=logs.append, clock=lambda: T, data_dir=d)
    finally:
        gf._files = real
    assert x.seen == {} and any("smartfeed: couldn't read back" in m for m in logs)


def test_refusals_and_odd_answers_back_off_and_log_once_per_streak():
    d, store, logs, x = mk(Resp(429), Resp(200, bad=True), Resp(body={"code": 1, "data": None}),
                           Resp(body=["odd"]), requests.ConnectionError("down"), page(trade(1)))
    waits = []
    for i in range(6):
        x.step(T + i)
        waits.append(x.next_wait)
    assert waits == [SMART_BACKOFF_S] + [SMART_RETRY_S] * 4 + [SMART_EVERY_S]       # refusal: long
    assert x.stats["errors"] == 5 and x.stats["saved"] == 1
    assert len([m for m in logs if "didn't answer" in m]) == 1 and logs[0].startswith("smartfeed:")
    assert "HTTP 429" in logs[0] and "answers again (after 5 failed tries)" in logs[-1]


def test_a_restart_never_saves_a_trade_twice():
    d, store, logs, x = mk(page(trade(2), trade(1)))
    x.step(T)
    store.flush()
    again = SmartFeed(store, session=Session(page(trade(3), trade(2), trade(1))), log=logs.append,
                      clock=lambda: T + 60, data_dir=d)          # a new process reads back what's saved
    again.step(T + 60)
    assert sorted(r["tx"] for r in saved(d, store)) == ["tx1", "tx2", "tx3"] and again.stats["saved"] == 1


def test_a_restart_reads_todays_file_and_yesterdays_only_in_the_first_hour_after_midnight_utc():
    d, store, logs, x = mk()
    seen_days = []
    import tracker.gmgnfeed as gf
    real = gf._files
    gf._files = lambda data_dir, kind, days: seen_days.append((kind, sorted(days))) or []
    try:
        x.prime(d, 1792368000.0 + 1800)                           # 00:30 UTC: yesterday's file still counts
        x.prime(d, 1792368000.0 + 7200)                           # 02:00 UTC: today's only
    finally:
        gf._files = real
    assert seen_days == [("smartbuys", ["2026-10-18", "2026-10-19"]), ("smartbuys", ["2026-10-19"])]


def test_memory_of_seen_trades_is_bounded():
    d, store, logs, x = mk()
    for i in range(x.SEEN_MAX + 10):
        x._remember(f"id{i}")
    assert len(x.seen) == x.SEEN_MAX and "id0" not in x.seen and f"id{x.SEEN_MAX + 9}" in x.seen


def test_run_waits_the_normal_interval_or_backs_off_and_survives_a_crash():
    d, store, logs, x = mk()
    waits, results = [], [True, False]

    def step(now):
        if not results:
            raise RuntimeError("odd answer")
        return results.pop(0)

    class Stop:
        def __init__(self): self.n = 0
        def is_set(self): return self.n >= 3
        def wait(self, s): waits.append(s); self.n += 1
    x.step, x.stop = step, Stop()
    x.next_wait = SMART_BACKOFF_S                             # as a refusal would leave it
    x.run()
    assert waits == [SMART_EVERY_S, SMART_BACKOFF_S, SMART_RETRY_S] and x.stats["errors"] == 1
    assert any("RuntimeError: odd answer" in m for m in logs)


def test_it_sends_a_browser_identity_with_gmgns_referer():
    d, store, logs, x = mk()
    assert "Mozilla" in x.session.headers["User-Agent"] and x.session.headers == HEADERS     # refused without Referer
    assert x.session.headers["Referer"].startswith("https://gmgn.ai/") and x.name == "smartfeed"


def test_polls_every_15_s():
    assert SMART_EVERY_S == 15 and SMART_RETRY_S >= SMART_EVERY_S and SMART_BACKOFF_S >= 120


if __name__ == "__main__": run(globals())
