import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import base64
import hashlib
import json
import random
import sqlite3
import struct
import tempfile
from tests._t import run
from tracker import misscheck as mc
from tracker.config import GRADE1M_AGE_H, MOMENTS_MIN
from tracker.grader import grade
from tracker.store import Store
from tracker.tradefeed import PUMP, TRADE_EVENT, b58

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIX = json.loads((ROOT / "tests" / "fixtures" / "helius_logs_sample.json").read_text(encoding="utf-8"))
FIX_MINT = "EDWudYYu2y9P6yEum2GBuxm7p3TBr2yrSzk9StFgpump"      # the coin traded in the fixture's first buy
KEY = "abcd1234-ef56-7890-abcd-ef1234567890"
DAY = 1792195200.0                                             # 2026-10-17 00:00 UTC
NOW = DAY + 3 * 86400
COMPLETE = hashlib.sha256(b"event:CompleteEvent").digest()[:8]
USER = bytes(range(32))


def mint_of(seed):
    raw = hashlib.sha256(seed.encode()).digest()
    return raw, b58(raw)


def event(mint_raw, ts, price, buy=True):
    """pump.fun TradeEvent bytes (the front fields tradefeed.decode_trade reads), at `price` SOL per token."""
    vtok = 10 ** 15                                            # 1e9 tokens (6 decimals)
    vsol = int(round(price * 1e18))                            # (vsol / 1e9) / (vtok / 1e6) == price
    return (TRADE_EVENT + mint_raw + struct.pack("<QQ", 10 ** 8, 10 ** 9) + bytes([1 if buy else 0]) + USER
            + struct.pack("<qQQ", int(ts), vsol, vtok))


def tx(datas, ts, program=PUMP):
    logs = [f"Program {program} invoke [1]"] + ["Program data: " + base64.b64encode(d).decode() for d in datas] + \
           [f"Program {program} success"]
    return {"slot": int(ts), "blockTime": int(ts), "meta": {"err": None, "logMessages": logs}, "transaction": {},
            "transactionIndex": 0, "version": 0}


def trade_txs(mint_raw, prices):
    """[(ts, price)] -> one transaction per trade."""
    return [tx([event(mint_raw, t, p)], t) for t, p in prices]


class Resp:
    def __init__(self, status, body):
        self.status_code, self.body = status, body

    def json(self):
        return self.body


class FakeHelius:
    """getTransactionsForAddress like Helius: pages of up to `limit`, then (like the real one, 20 Oct) a token even
    after a short page, and an empty last page. `boom` = exceptions to raise first."""
    def __init__(self, by_mint=None, boom=None, status=200, always_token=True):
        self.by_mint, self.boom, self.status, self.always_token = by_mint or {}, list(boom or []), status, always_token
        self.calls = []

    def __call__(self, url, json=None, timeout=None):
        self.calls.append((url, json))
        if self.boom:
            raise self.boom.pop(0)
        if self.status != 200:
            return Resp(self.status, {"error": {"code": -1, "message": "nope"}})
        mint, opts = json["params"]
        txs = [t for t in self.by_mint.get(mint, [])
               if opts["filters"]["blockTime"]["gte"] <= t["blockTime"] <= opts["filters"]["blockTime"]["lte"]]
        start = int(opts.get("paginationToken") or 0)
        page = txs[start:start + opts["limit"]]
        more = start + len(page) < len(txs)
        token = str(start + len(page)) if (more or (self.always_token and page)) else None
        return Resp(200, {"jsonrpc": "2.0", "id": 1, "result": {"data": page, "paginationToken": token}})


def tracker_with(coins):
    d = pathlib.Path(tempfile.mkdtemp())
    s = Store(d / "v1", clock=lambda: NOW)
    for c in coins:
        s.add_coin({"mint": c["mint"], "created": c["created"], "instant": c.get("instant", 0)})
        f = {k: c[k] for k in ("trades_saved", "x2_seen", "dead") if k in c}
        if f:
            s.update_coin(c["mint"], **f)
        if c.get("migrated"):
            s.mark_migrated(c["mint"], c["migrated"])
    s.flush()
    return d, s


def checker(d, post, **kw):
    opts = dict(share=1.0, budget=100_000, start=DAY, gap_s=0, stop_on_short=False, max_pages=20)
    opts.update(kw)
    logs = []
    c = mc.Checker(KEY, post, d / "v1" / "tracker.db", d / "v1" / "misscheck.db", clock=lambda: NOW,
                   sleep=lambda s: None, log=logs.append, **opts)
    return c, logs


# ---------------------------------------------------------------- choosing coins
def test_the_sample_is_fixed_and_about_the_share():
    rnd = random.Random(7)
    mints = [b58(bytes(rnd.randrange(256) for _ in range(32))) for _ in range(20000)]
    picked = [m for m in mints if mc.in_sample(m, 0.06)]
    assert 0.05 < len(picked) / len(mints) < 0.07
    assert picked == [m for m in mints if mc.in_sample(m, 0.06)]            # same answer every time
    assert set(m for m in mints if mc.in_sample(m, 0.03)) <= set(picked)    # a bigger share keeps the smaller one
    assert not any(mc.in_sample(m, 0) for m in mints) and all(mc.in_sample(m, 1.0) for m in mints)


def test_the_pool_is_only_coins_the_tracker_never_grades_old_enough_and_from_the_start_day():
    base = NOW - 30 * 3600
    d, s = tracker_with([
        {"mint": "OK1", "created": base},
        {"mint": "OK2", "created": NOW - 71 * 3600, "dead": 1},
        {"mint": "MIG", "created": base, "migrated": base + 600},
        {"mint": "TS", "created": base, "trades_saved": 120},
        {"mint": "X2", "created": base, "x2_seen": 1},
        {"mint": "INST", "created": base, "instant": 1},
        {"mint": "YOUNG", "created": NOW - 25 * 3600},
        {"mint": "BEFORE", "created": DAY - 60},
    ])
    c, _ = checker(d, FakeHelius())
    assert [m for m, _ in c.pool(NOW)] == ["OK2", "OK1"]                    # oldest first
    c.db.save("OK2", NOW - 71 * 3600, NOW, {"status": "graded", "grades": {}})
    assert [m for m, _ in c.pool(NOW)] == ["OK1"]                           # done coins aren't checked again


def test_reads_the_tracker_db_read_only():
    d, s = tracker_with([{"mint": "OK1", "created": NOW - 30 * 3600}])
    c, _ = checker(d, FakeHelius())
    c.pool(NOW)
    try:
        c.tracker.execute("UPDATE coins SET dead=1")
        assert False, "the check must not be able to write tracker.db"
    except sqlite3.OperationalError:
        pass


# ---------------------------------------------------------------- fetching + credits
def test_follows_every_page_and_counts_credits_like_helius():
    raw, m = mint_of("busy")
    txs = trade_txs(raw, [(DAY + i, 1e-8) for i in range(2151)])
    post = FakeHelius({m: txs})
    got = mc.fetch(post, "URL", m, DAY - 60, DAY + 90000, max_pages=20, stop_on_short=False, sleep=lambda s: None,
                   gap_s=0)
    assert len(got["txs"]) == 2151 and got["pages"] == 4 and got["complete"] and not got["short_then_more"]
    assert got["credits"] == 100 + 100 + 20 + 10                           # 10 per 100 rounded up, 10 at least
    assert post.calls[0][1]["params"][1]["filters"]["status"] == "succeeded"
    assert post.calls[0][1]["params"][1]["maxSupportedTransactionVersion"] == 1  # Helius refuses 0 (20 Oct)


def test_stop_on_short_page_skips_the_empty_last_call_and_a_later_page_is_noticed():
    raw, m = mint_of("quiet")
    post = FakeHelius({m: trade_txs(raw, [(DAY + 5, 1e-8)])})
    got = mc.fetch(post, "URL", m, DAY - 60, DAY + 90000, 20, True, lambda s: None, 0)
    assert got["pages"] == 1 and got["credits"] == 10 and got["complete"]
    got = mc.fetch(post, "URL", m, DAY - 60, DAY + 90000, 20, False, lambda s: None, 0)
    assert got["pages"] == 2 and got["credits"] == 20 and not got["short_then_more"]

    class Odd(FakeHelius):                         # a short page that is NOT the end: must be recorded
        def __call__(self, url, json=None, timeout=None):
            r = super().__call__(url, json, timeout)
            if not json["params"][1].get("paginationToken"):
                r.body["result"]["data"] = r.body["result"]["data"][:3]
                r.body["result"]["paginationToken"] = "3"
            return r
    got = mc.fetch(Odd({m: trade_txs(raw, [(DAY + i, 1e-8) for i in range(10)])}), "URL", m, DAY - 60, DAY + 90000,
                   20, False, lambda s: None, 0)
    assert got["short_then_more"] and len(got["txs"]) == 10


def test_errors_cost_nothing_are_retried_then_given_up_and_never_show_the_key():
    raw, m = mint_of("err")
    d, s = tracker_with([{"mint": m, "created": NOW - 30 * 3600}])
    boom = [ConnectionError(f"failed to reach https://mainnet.helius-rpc.com/?api-key={KEY}")] * 9
    post = FakeHelius(boom=boom)
    c, logs = checker(d, post)
    c.step(NOW)
    row = c.db.row(m)
    assert row["status"] == "error" and row["attempts"] == 1 and c.db.month_credits(NOW) == 0
    assert all(KEY not in l for l in logs) and any("error" in l for l in logs)
    c.step(NOW + 1)                                                          # not again before the retry wait
    assert c.db.row(m)["attempts"] == 1
    t = NOW
    for _ in range(mc.MAX_ATTEMPTS):
        t += mc.RETRY_S + 1
        c.clock = lambda t=t: t
        c.step(t)
    assert c.db.row(m)["status"] == "failed" and c.db.row(m)["attempts"] == mc.MAX_ATTEMPTS


def test_the_credit_budget_stops_all_calls():
    raw, m = mint_of("budget")
    d, s = tracker_with([{"mint": m, "created": NOW - 30 * 3600}])
    post = FakeHelius({m: trade_txs(raw, [(NOW - 30 * 3600 + 5, 1e-8)])})
    c, logs = checker(d, post, budget=10)
    c.db.add_credits(NOW, 10, 1)
    assert c.step(NOW) == 0 and post.calls == [] and any("budget" in l for l in logs)


# ---------------------------------------------------------------- judging a coin
def test_grades_a_coin_from_its_trades_with_the_trackers_own_rule():
    raw, m = mint_of("runner")
    t0 = NOW - 30 * 3600
    prices = [(t0 + 10 + 60 * i, 1e-8) for i in range(12)]                # flat for 12 minutes
    prices += [(t0 + 3600 + 60 * i, 1.2e-7) for i in range(10)]           # 12x at hour 1, held for 10 minutes
    prices += [(t0 + 7200, 2e-9)]
    d, s = tracker_with([{"mint": m, "created": t0}])
    c, _ = checker(d, FakeHelius({m: trade_txs(raw, prices)}))
    assert c.step(NOW) == 1
    row = c.db.row(m)
    assert row["status"] == "graded" and row["runner"] == 1 and row["trades"] == len(prices)
    c1m, c5m = mc.candles(mc.decode([t for t in trade_txs(raw, prices)], m)[0], t0)
    for mo in MOMENTS_MIN:
        want = grade(mo, t0, c1m, c5m)
        got = c.db.grades(m).get(mo)
        assert (got is None) == (want is None)
        if want:
            assert got["runner"] == want["runner"] and abs(got["entry"] - want["entry"]) < 1e-18
            assert abs(got["peak"] - want["peak"]) < 1e-18
    assert c.db.grades(m)[2]["runner"] == 1
    assert c.db.runner_trades(m) and len(c.db.runner_trades(m)) == len(prices)   # kept to study the misses


def test_candles_are_one_minute_until_hour_15_then_five_minute_like_the_tracker():
    t0 = DAY
    trades = [{"ts": t0 + 30, "price_sol": 1.0}, {"ts": t0 + 50, "price_sol": 3.0}, {"ts": t0 + 70, "price_sol": 2.0},
              {"ts": t0 + 16 * 3600 + 10, "price_sol": 5.0}, {"ts": t0 + 16 * 3600 + 200, "price_sol": 4.0}]
    c1m, c5m = mc.candles(trades, t0)
    assert c1m == [(t0, 1.0, 3.0, 1.0, 3.0), (t0 + 60, 2.0, 2.0, 2.0, 2.0)]   # nothing at/after hour 15
    assert all(c[0] < t0 + GRADE1M_AGE_H * 3600 for c in c1m)
    late = [c for c in c5m if c[0] >= t0 + 16 * 3600]
    assert late == [(t0 + 16 * 3600, 5.0, 5.0, 4.0, 4.0)]                    # one 5-minute candle, open..close


def test_a_short_late_spike_counts_like_the_tracker_counts_it():
    """A 10x for 2 minutes at hour 20 sits inside ONE 5-minute candle: the tracker (5-minute candles after hour 15)
    doesn't call it held, so neither does the check."""
    raw, m = mint_of("late-spike")
    t0 = NOW - 30 * 3600
    base = t0 + 20 * 3600 // 300 * 300
    prices = [(t0 + 10, 1e-8), (t0 + 200, 1e-8)] + [(base + 10, 1.2e-7), (base + 70, 1.2e-7), (base + 200, 1e-8)]
    d, s = tracker_with([{"mint": m, "created": t0}])
    c, _ = checker(d, FakeHelius({m: trade_txs(raw, prices)}))
    c.step(NOW)
    assert c.db.row(m)["status"] == "graded" and c.db.row(m)["runner"] == 0


def test_real_fixture_transaction_decodes():
    msg = FIX["messages"]["buy"][0]["params"]["result"]["value"]
    item = {"slot": 1, "blockTime": 1, "meta": {"err": None, "logMessages": msg["logs"]}, "version": 0}
    trades, graduated, odd = mc.decode([item], FIX_MINT)
    assert len(trades) == 1 and trades[0]["mint"] == FIX_MINT and not graduated and odd == 0


def test_a_coin_whose_curve_completed_is_noted_not_graded():
    raw, m = mint_of("grad")
    t0 = NOW - 30 * 3600
    txs = trade_txs(raw, [(t0 + 10, 1e-8)]) + [tx([event(raw, t0 + 900, 4e-7), COMPLETE + USER + raw + USER], t0 + 900)]
    d, s = tracker_with([{"mint": m, "created": t0}])
    c, _ = checker(d, FakeHelius({m: txs}))
    c.step(NOW)
    assert c.db.row(m)["status"] == "graduated" and c.db.grades(m) == {}


def test_a_coin_with_no_trades_and_a_token_that_is_not_a_pump_coin():
    raw, m = mint_of("none")
    raw2, m2 = mint_of("usdc-like")
    t0 = NOW - 30 * 3600
    other = [tx([b"\x01" * 40], t0 + i, program="Other111111111111111111111111111111111111111") for i in range(1500)]
    d, s = tracker_with([{"mint": m, "created": t0}, {"mint": m2, "created": t0 + 1}])
    post = FakeHelius({m: [], m2: other})
    c, _ = checker(d, post)
    c.step(NOW)
    assert c.db.row(m)["status"] == "no_trades"
    assert c.db.row(m2)["status"] == "not_pump" and c.db.row(m2)["pages"] == 1   # stopped after one full page


def test_a_coin_traded_in_another_currency_is_noted_not_graded():
    """20 Oct, real coin DywZVK..: its curve trades in USDC, so pump.fun's TradeEvent carries 0 SOL and 0 SOL reserves
    (price 0). The check can't price it: noted, never graded as "did not run"."""
    raw, m = mint_of("usdc-curve")
    t0 = NOW - 30 * 3600
    d, s = tracker_with([{"mint": m, "created": t0}])
    c, _ = checker(d, FakeHelius({m: trade_txs(raw, [(t0 + 10 + i, 0.0) for i in range(30)])}))
    c.step(NOW)
    assert c.db.row(m)["status"] == "not_sol" and c.db.grades(m) == {}
    assert "not_sol" in mc.FINAL and "another currency" in mc.report(c.db, c.tracker, NOW, share=1.0)


def test_a_coin_too_busy_for_the_page_limit_is_noted_not_graded():
    raw, m = mint_of("too-busy")
    t0 = NOW - 30 * 3600
    d, s = tracker_with([{"mint": m, "created": t0}])
    c, _ = checker(d, FakeHelius({m: trade_txs(raw, [(t0 + i, 1e-8) for i in range(2500)])}), max_pages=2)
    c.step(NOW)
    row = c.db.row(m)
    assert row["status"] == "too_busy" and row["pages"] == 2 and c.db.grades(m) == {}


def test_restart_keeps_results_and_this_months_credits():
    raw, m = mint_of("restart")
    t0 = NOW - 30 * 3600
    d, s = tracker_with([{"mint": m, "created": t0}])
    post = FakeHelius({m: trade_txs(raw, [(t0 + 10, 1e-8)])})
    c, _ = checker(d, post)
    c.step(NOW)
    spent = c.db.month_credits(NOW)
    assert spent == 20
    c2, _ = checker(d, post)
    assert c2.db.month_credits(NOW) == spent and c2.pool(NOW) == [] and c2.step(NOW) == 0


def test_too_many_requests_pauses_every_call_for_a_minute():
    raw, m = mint_of("429")
    raw2, m2 = mint_of("429b")
    d, s = tracker_with([{"mint": m, "created": NOW - 30 * 3600}, {"mint": m2, "created": NOW - 29 * 3600}])
    post = FakeHelius(status=429)
    c, logs = checker(d, post)
    assert c.step(NOW) == 1 and len(post.calls) == 1                      # stopped after the first refusal
    assert c.step(NOW + 30) == 0 and len(post.calls) == 1
    assert c.db.row(m)["status"] == "error" and c.db.month_credits(NOW) == 0


def test_validate_compares_with_the_trackers_grades():
    t0 = NOW - 40 * 3600
    raw, m = mint_of("val-runner")
    raw2, m2 = mint_of("val-flat")
    run_prices = [(t0 + 10 + 60 * i, 1e-8) for i in range(5)] + [(t0 + 1800 + 60 * i, 1.5e-7) for i in range(5)]
    flat_prices = [(t0 + 20 + 60 * i, 1e-8) for i in range(30)]
    d, s = tracker_with([{"mint": m, "created": t0, "x2_seen": 1}, {"mint": m2, "created": t0, "trades_saved": 40}])
    for mint, raw_m, prices in ((m, raw, run_prices), (m2, raw2, flat_prices)):
        c1m, c5m = mc.candles(mc.decode(trade_txs(raw_m, prices), mint)[0], t0)
        for mo in MOMENTS_MIN:
            g = grade(mo, t0, c1m, c5m)
            if g:
                s.put_grade(mint, mo, {**g, "graduated": 0, "instant": 0, "audit": 0})
        s.update_coin(mint, graded=1)
    s.put_grade(m2, 60, {"alertable": 1, "entry": 1.0, "peak": 20.0, "runner": 1, "mins_to_10x": 1, "dip": 1,
                         "p24": 1, "coarse": 0, "graduated": 0, "instant": 0, "audit": 0})   # one grade made to differ
    post = FakeHelius({m: trade_txs(raw, run_prices), m2: trade_txs(raw2, flat_prices)})
    c, _ = checker(d, post)
    logs = []
    same, diff = mc.validate(c, 2, NOW, log=logs.append)
    assert diff == 1 and same >= 10 and any("minute 60: tracker 1, Helius 0" in l for l in logs)
    assert c.db.month_credits(NOW) > 0 and c.db.row(m) is None            # credits counted, nothing else saved


def test_run_refuses_on_the_laptop_and_when_switched_off():
    d = pathlib.Path(tempfile.mkdtemp())
    root, on = mc.ROOT, mc.MISS_ON
    try:
        mc.ROOT = d
        (d / "MOVED_TO_SERVER").write_text("x")
        assert mc.main(["run"]) == 2
        (d / "MOVED_TO_SERVER").unlink()
        mc.MISS_ON = False
        assert mc.main(["run"]) == 2
    finally:
        mc.ROOT, mc.MISS_ON = root, on


# ---------------------------------------------------------------- the report
def test_report_in_plain_words():
    t0 = DAY + 3600
    coins = [{"mint": f"NC{i}", "created": t0 + i} for i in range(40)]
    d, s = tracker_with(coins + [{"mint": "CAND", "created": t0, "x2_seen": 1}])
    s.put_grade("CAND", 2, {"alertable": 1, "entry": 1.0, "peak": 11.0, "runner": 1, "mins_to_10x": 3, "dip": 1,
                            "p24": 1, "coarse": 0, "graduated": 0, "instant": 0, "audit": 0})
    s.flush()
    c, _ = checker(d, FakeHelius(), share=0.5)
    for i in range(10):
        c.db.save(f"NC{i}", t0 + i, NOW, {"status": "graded", "grades": {}, "runner": 0, "credits": 20})
    c.db.save("NC10", t0 + 10, NOW, {"status": "graded", "runner": 1, "credits": 400,
                                     "grades": {2: {"alertable": 1, "entry": 1.0, "peak": 12.0, "runner": 1,
                                                    "mins_to_10x": 30, "dip": 1, "p24": 1, "coarse": 0}}})
    text = mc.report(c.db, c.tracker, NOW, share=0.5)
    assert "2026-10-17" in text and "checked 11" in text and "missed runners found 1" in text
    assert "tracker's own runners 1" in text and "credits" in text


run(globals())
