import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import contextlib
import copy
import io
import itertools
import json
import os
import sqlite3
import tempfile
import threading
from tests._t import run
from tracker import tradefeed as tf
from tracker.config import HELIUS_BACKOFF_S, HELIUS_PING_S, HELIUS_REQ_PER_S, HELIUS_WATCH_S
from tracker.dataset import _files, _read
from tracker.store import Store

ROOT = pathlib.Path(__file__).resolve().parents[1]
# Captured once (18 Oct, a few seconds) from the PUBLIC node's logsSubscribe: real pump.fun transactions. The same
# decode was checked that day against pump.fun's own trade list for an older coin: SOL, tokens, price, wallet, time
# and side all equal.
FIX = json.loads((ROOT / "tests" / "fixtures" / "helius_logs_sample.json").read_text(encoding="utf-8"))
BUY = FIX["messages"]["buy"][0]
SELL = FIX["messages"]["sell"][0]
MINT = "EDWudYYu2y9P6yEum2GBuxm7p3TBr2yrSzk9StFgpump"          # the coin traded in BUY
MINT2 = "4X5VEkYLQXV1gs6pdtUey8oQMCTvgvGrBss7pFp2pump"         # the coin traded in SELL
KEY = "abcd1234-ef56-7890-abcd-ef1234567890"
T = 1792372570.0


def logs_of(msg):
    return msg["params"]["result"]["value"]["logs"]


def data_line(msg):
    return next(l for l in logs_of(msg) if l.startswith("Program data: ") and "vdt/0" in l)


class Clock:
    def __init__(self, t=T):
        self.t = t

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class FakeWS:
    """Helius-like: answers (un)subscribe requests, hands out queued messages; waiting for one lets time pass."""
    def __init__(self, server):
        self.server, self.inbox, self.closed, self.pings = server, [], False, 0

    def send(self, text):
        if self.closed:
            raise ConnectionError("closed")
        d = json.loads(text)
        self.server.sent.append((self.server.clock.t, d))
        if not self.server.auto_reply:
            return
        if d["method"] == "logsSubscribe":
            sid = next(self.server.sids)
            self.server.subs[d["params"][0]["mentions"][0]] = sid
            self.inbox.append(json.dumps({"jsonrpc": "2.0", "result": sid, "id": d["id"]}))
        elif d["method"] == "logsUnsubscribe":
            self.inbox.append(json.dumps({"jsonrpc": "2.0", "result": True, "id": d["id"]}))

    def recv(self, timeout=None):
        if self.server.break_next:
            self.server.break_next = False
            raise ConnectionError(f"reset by peer at wss://mainnet.helius-rpc.com/?api-key={KEY}")
        if self.server.freeze:                          # the PC sleeps while the loop waits here
            self.server.clock.t += self.server.freeze
            self.server.freeze = 0
        if self.inbox:
            return self.inbox.pop(0)
        self.server.clock.t += timeout or 0
        raise TimeoutError

    def ping(self):
        self.pings += 1
        e = threading.Event()
        if self.server.pong:
            e.set()
        return e

    def close(self):
        self.closed = True


class Server:
    def __init__(self, clock):
        self.clock, self.sent, self.subs, self.sids, self.conns = clock, [], {}, itertools.count(100), []
        self.urls, self.pong, self.refuse, self.break_next, self.auto_reply = [], True, 0, False, True
        self.freeze = self.connect_delay = 0

    def connect(self, url):
        self.urls.append(url)
        self.clock.t += self.connect_delay
        if self.refuse:
            self.refuse -= 1
            raise OSError(f"can't reach {url}")
        ws = FakeWS(self)
        self.conns.append(ws)
        return ws

    def notify(self, mint, msg, err=None):
        m = copy.deepcopy(msg)
        m["params"]["subscription"] = self.subs[mint]
        if err is not None:
            m["params"]["result"]["value"]["err"] = err
        self.conns[-1].inbox.append(json.dumps(m))

    def methods(self, name):
        return [d for _, d in self.sent if d["method"] == name]


def mk(**kw):
    d = pathlib.Path(tempfile.mkdtemp())
    clock = Clock()
    tracker = Store(d / "v1", clock=clock)                  # the "live tracker": its own writer connection, WAL
    srv = Server(clock)
    logs = []
    c = tf.Collector(KEY, tf.CoinSource(d / "v1" / "tracker.db", log=logs.append), srv.connect,
                     out_dir=d / "helius-test", clock=clock, sleep=clock.sleep, log=logs.append, **kw)
    c.until = T + 10 * 3600
    return d, clock, tracker, srv, c, logs


def coin(tracker, mint, created, instant=0):
    tracker.add_coin({"mint": mint, "created": created, "instant": instant})


def until(c, clock, t):
    while clock.t < t and c.stopped is None:
        c.step()


def saved(d, kind):
    return [r for p in _files(d / "helius-test", kind) for r in _read(p)]


def everything_written(d):
    return "".join(p.read_bytes().decode("latin-1") for p in (d / "helius-test").rglob("*") if p.is_file()) + \
        "".join(r and json.dumps(r) for k in ("livetrades", "windows") for r in saved(d, k))


# ---------------------------------------------------------------- decoding
def test_decodes_real_trade_events_from_the_public_node_sample():
    t, bad, cut = tf.trades_in_logs(logs_of(BUY))
    assert (bad, cut) == (0, False) and len(t) == 1
    assert t[0] == {"mint": MINT, "side": "b", "sol": 0.488888888, "tokens": 7188873.771422,
                    "wallet": "AqYkxcgQY2NpyY76e91ePbaH7yP5FXFDgvjd2cJAUPwV", "ts": 1792372579,
                    "price_sol": t[0]["price_sol"]}
    assert abs(t[0]["price_sol"] / 6.872064592324366e-08 - 1) < 1e-12
    s, _, _ = tf.trades_in_logs(logs_of(SELL))
    assert s[0]["mint"] == MINT2 and s[0]["side"] == "s" and s[0]["sol"] == 0.02390003
    assert s[0]["wallet"] == "3Vmg3t61VGWdtij62y1t6pqQx8YZKLcidvKHzQQyH3Fp" and s[0]["tokens"] == 93275.894015
    for m in FIX["messages"]["buy"] + FIX["messages"]["sell"]:
        (x,), _, _ = tf.trades_in_logs(logs_of(m))
        assert 0 < x["sol"] < 1000 and x["tokens"] > 0 and 32 <= len(x["wallet"]) <= 44 and x["mint"].endswith("pump")
    assert FIX["messages"]["failed"][0]["params"]["result"]["value"]["err"] is not None
    # PumpSwap's own events (another program, other ids) are not curve trades
    assert tf.trades_in_logs(logs_of(FIX["messages"]["no_trade"][0])) == ([], 0, False)


def test_a_trade_event_logged_by_another_program_is_ignored():
    line = data_line(BUY)
    fake = ["Program Fake1111111111111111111111111111111111 invoke [1]", line,
            "Program Fake1111111111111111111111111111111111 success"]
    assert tf.trades_in_logs(fake) == ([], 0, False)
    real = [f"Program {tf.PUMP} invoke [1]", line, f"Program {tf.PUMP} success"]
    assert len(tf.trades_in_logs(real)[0]) == 1
    # after pump.fun returned, a line from the calling program isn't pump.fun's
    after = [f"Program Router11 invoke [1]", f"Program {tf.PUMP} invoke [2]", f"Program {tf.PUMP} success", line,
             "Program Router11 success"]
    assert tf.trades_in_logs(after)[0] == []
    assert tf.trades_in_logs(fake[:1] + [f"Program {tf.PUMP} invoke [2]", line, f"Program {tf.PUMP} failed: x"])[0]


def test_broken_trade_lines_are_counted_not_saved():
    import base64
    raw = base64.b64decode(data_line(BUY)[14:])
    short = "Program data: " + base64.b64encode(raw[:100]).decode()
    odd_side = bytearray(raw)
    odd_side[56] = 7
    weird = "Program data: " + base64.b64encode(bytes(odd_side)).decode()
    logs = [f"Program {tf.PUMP} invoke [1]", short, "Program data: not*base64!", weird, data_line(BUY),
            "Log truncated", f"Program {tf.PUMP} success", None]
    t, bad, cut = tf.trades_in_logs(logs)
    assert len(t) == 1 and bad == 3 and cut is True
    assert tf.trades_in_logs(None) == ([], 0, False)


# ---------------------------------------------------------------- the key
def test_reads_the_key_and_never_shows_it():
    d = pathlib.Path(tempfile.mkdtemp())
    f = d / "helius_key.txt"
    f.write_text(f"  {KEY}\n", encoding="utf-8")
    assert tf.read_key(f) == KEY
    f.write_text(f"\ufeffhttps://mainnet.helius-rpc.com/?api-key={KEY}\n", encoding="utf-8")
    assert tf.read_key(f) == KEY
    f.write_text(f"wss://mainnet.helius-rpc.com/?foo=1&api-key={KEY}&x=2", encoding="utf-8")
    assert tf.read_key(f) == KEY
    for bad in ("", "short", "has spaces in it ok", "x" * 200):
        f.write_text(bad, encoding="utf-8")
        assert tf.read_key(f) is None
    assert tf.read_key(d / "missing.txt") is None
    msg = f"InvalidURI: wss://mainnet.helius-rpc.com/?api-key={KEY} isn't valid; key {KEY}"
    out = tf.scrub(msg, KEY)
    assert KEY not in out and "api-key=***" in out
    assert KEY not in tf.scrub(f"url ?api-key={KEY}&x=1")       # even without knowing the key
    assert tf.scrub(ValueError("plain"), KEY) == "plain"


def test_connection_errors_never_print_the_key():
    d, clock, tracker, srv, c, logs = mk()
    srv.refuse = 2                                       # its error message holds the whole URL
    coin(tracker, MINT, T)
    until(c, clock, T + 10)
    assert len(srv.urls) == 3 and all(KEY in u for u in srv.urls)        # the key does go to Helius...
    assert any("can't connect" in l for l in logs)
    assert c.watch[MINT]["sub"] is not None                               # ...and it got through on the third try
    srv.break_next = True
    until(c, clock, T + 20)
    c.stop(clock.t, "test")
    assert all(KEY not in l for l in logs) and any("lost" in l for l in logs)    # ...but never to the screen
    assert KEY not in everything_written(d)


# ---------------------------------------------------------------- subscribe / unsubscribe
def test_streams_each_new_coin_for_its_first_10_minutes():
    d, clock, tracker, srv, c, logs = mk()
    coin(tracker, MINT, T - 1)
    until(c, clock, T + 3)
    (sub,) = srv.methods("logsSubscribe")
    assert sub["params"] == [{"mentions": [MINT]}, {"commitment": "confirmed"}]
    w = c.watch[MINT]
    sid = srv.subs[MINT]
    assert w["sub"] == sid and T <= w["from"] <= T + 2 and c.stats["subs"] == 1
    srv.notify(MINT, BUY)
    until(c, clock, T + 5)
    assert c.stats["trades"] == 1 and len(c.lags) == 1
    until(c, clock, T - 1 + HELIUS_WATCH_S - 1)
    assert not srv.methods("logsUnsubscribe") and MINT in c.watch
    until(c, clock, T - 1 + HELIUS_WATCH_S + 1)
    (un,) = srv.methods("logsUnsubscribe")
    assert un["params"] == [sid] and MINT not in c.watch and c.conns[0].count == 0
    srv.conns[-1].inbox.append(json.dumps({**BUY, "params": {**BUY["params"], "subscription": sid}}))
    until(c, clock, T + HELIUS_WATCH_S + 3)
    assert c.stats["late"] == 1 and c.stats["trades"] == 1             # after its unsubscribe: not saved
    c.stop(clock.t, "test")
    (row,) = saved(d, "livetrades")
    v = BUY["params"]["result"]
    assert row["mint"] == MINT and row["sig"] == v["value"]["signature"] and row["slot"] == v["context"]["slot"]
    (x,) = row["new"]
    assert x[:5] == [1792372579, "AqYkxcgQY2NpyY76e91ePbaH7yP5FXFDgvjd2cJAUPwV", "b", 0.488888888, 7188873.771422]
    assert x[6] == "c" and x[7] == v["context"]["slot"] * 1_000_000
    (win,) = saved(d, "windows")
    assert win["mint"] == MINT and win["from"] == w["from"] and win["end"] == "done"
    assert T - 1 + HELIUS_WATCH_S <= win["to"] <= T + HELIUS_WATCH_S and win["created"] == T - 1


def test_old_instant_and_overflow_coins_are_skipped():
    d, clock, tracker, srv, c, logs = mk(max_subs=1)
    coin(tracker, "OLD1", T - 62)                       # still read (5 s slack) but its start is gone
    coin(tracker, "INSTANT1", T, instant=1)
    coin(tracker, MINT, T - 0.5)
    coin(tracker, MINT2, T)
    until(c, clock, T + 3)
    assert c.stats["skipped_old"] == 1 and c.stats["skipped_instant"] == 1
    assert c.stats["skipped_full"] == 1 and len(srv.methods("logsSubscribe")) == 1
    assert list(c.watch) == [MINT2]                     # youngest first; the older one found no room
    assert c.conns[0].count == 1


def test_a_coin_whose_10_minutes_end_while_asking_is_unsubscribed_on_the_answer():
    d, clock, tracker, srv, c, logs = mk()
    srv.auto_reply = False
    coin(tracker, MINT, T)
    c.step()                                             # polled, connected, asked
    assert srv.methods("logsSubscribe") and c.watch[MINT]["sub"] is None
    until(c, clock, T + HELIUS_WATCH_S + 1)              # its time is up before the answer
    assert MINT not in c.watch and c.conns[0].count == 0
    srv.conns[-1].inbox.append(json.dumps({"jsonrpc": "2.0", "result": 555, "id": 1}))
    until(c, clock, clock.t + 2)
    assert srv.methods("logsUnsubscribe")[0]["params"] == [555]
    c.files.flush()
    assert saved(d, "windows") == []                     # never streamed: no window


def test_failed_odd_and_repeated_messages_are_counted():
    d, clock, tracker, srv, c, logs = mk()
    coin(tracker, MINT, T)
    until(c, clock, T + 3)
    srv.notify(MINT, BUY)
    srv.notify(MINT, BUY)                                # the same transaction again
    srv.notify(MINT, BUY, err={"InstructionError": [0, {"Custom": 6000}]})
    srv.notify(MINT, SELL)                               # mentions our coin but trades another one
    srv.notify(MINT, FIX["messages"]["no_trade"][0])
    srv.conns[-1].inbox += ["not json", "[1, 2]", json.dumps({"jsonrpc": "2.0", "method": "logsNotification"}),
                            json.dumps({"jsonrpc": "2.0", "method": "somethingElse", "params": {}})]
    until(c, clock, T + 6)
    s = c.stats
    assert (s["trades"], s["repeats"], s["failed_tx"], s["other_mint"], s["no_trade"]) == (1, 1, 1, 1, 2)
    assert s["bad_msgs"] == 3 and s["other_msgs"] == 1 and s["msgs"] == 10 and s["bytes"] > 10000


def test_two_trades_in_one_slot_keep_their_arrival_order():
    d, clock, tracker, srv, c, logs = mk()
    assert c._slot_key(5) == 5_000_000 and c._slot_key(5) == 5_000_001 and c._slot_key(6) == 6_000_000
    assert c._slot_key(None) == 0 and c._slot_key(-1) == 0


def test_requests_stay_under_the_per_second_limit():
    d, clock, tracker, srv, c, logs = mk()
    for i in range(12):
        coin(tracker, f"COIN{i:02d}", T - i * 0.01)
    until(c, clock, T + 4)
    times = [t for t, _ in srv.sent]
    assert len(times) == 12 and len(set(srv.subs)) == 12
    for t in times:
        assert sum(1 for u in times if t <= u < t + 1) <= HELIUS_REQ_PER_S
    assert times[-1] - times[0] >= 2                     # 12 at 5 a second take over 2 s


# ---------------------------------------------------------------- reconnects and pings
def test_reconnects_and_resubscribes_after_a_drop():
    d, clock, tracker, srv, c, logs = mk()
    coin(tracker, MINT, T)
    until(c, clock, T + 20)
    first_from = c.watch[MINT]["from"]
    srv.notify(MINT, FIX["messages"]["no_trade"][0])    # any message read is a sign of life
    until(c, clock, T + 30)
    alive = c.conns[0].alive_at
    assert T + 20 <= alive <= T + 20.5
    srv.break_next = True
    until(c, clock, T + 31)
    assert c.stats["reconnects"] == 1 and c.watch[MINT]["sub"] is None and MINT in c.want
    assert srv.conns[0].closed
    until(c, clock, T + 31 + HELIUS_BACKOFF_S[0] + 2)
    assert len(srv.conns) == 2 and len(srv.methods("logsSubscribe")) == 2
    assert c.watch[MINT]["sub"] is not None and c.watch[MINT]["from"] > T + 31
    srv.notify(MINT, BUY)
    until(c, clock, T + 40)
    assert c.stats["trades"] == 1 and c.conns[0].backoff == HELIUS_BACKOFF_S[0]
    c.stop(clock.t, "test")
    wins = saved(d, "windows")
    assert [w["end"] for w in wins] == ["drop", "stop"]
    # the window ends at the last sign of life, not when the reset was noticed; the rest is a gap
    assert wins[0]["from"] == first_from and wins[0]["to"] == alive and wins[1]["from"] > T + 31
    (gap,) = saved(d, "gaps")
    assert gap["from"] == alive and T + 30 <= gap["to"] <= T + 31.5 and gap["conn"] == 1 and "reset" in gap["why"]
    assert c.stats["frozen"] == 0


def test_reconnect_waits_grow():
    d, clock, tracker, srv, c, logs = mk()
    srv.refuse = 3
    until(c, clock, T + 1)
    assert len(srv.urls) == 1 and c.conns[0].backoff == 4
    until(c, clock, T + 2 + 4 + 8 + 1)
    assert len(srv.urls) == 4 and c.conns[0].ws is not None


def test_pings_each_minute_and_drops_a_silent_connection():
    d, clock, tracker, srv, c, logs = mk()
    coin(tracker, MINT, T)
    until(c, clock, T + HELIUS_PING_S - 2)
    assert srv.conns[0].pings == 0
    until(c, clock, T + HELIUS_PING_S + 1)
    assert srv.conns[0].pings == 1 and c.stats["reconnects"] == 0
    srv.pong = False
    until(c, clock, T + 2 * HELIUS_PING_S + 1)
    assert srv.conns[0].pings == 2 and c.stats["reconnects"] == 0       # this ping's answer is still awaited
    until(c, clock, T + 3 * HELIUS_PING_S + 1)
    assert c.stats["reconnects"] == 1 and any("ping" in l for l in logs)
    c.files.flush()
    (win,) = saved(d, "windows")                         # ends when the last ANSWERED ping was sent
    assert win["end"] == "drop" and T + HELIUS_PING_S <= win["to"] <= T + HELIUS_PING_S + 1
    until(c, clock, T + 3 * HELIUS_PING_S + 5)
    assert len(srv.conns) == 2 and c.watch[MINT]["sub"] is not None    # back, and the coin streams again


def test_a_silent_link_ends_windows_at_its_last_sign_of_life():
    d, clock, tracker, srv, c, logs = mk()
    coin(tracker, MINT, T)
    until(c, clock, T + 5)
    srv.notify(MINT, BUY)
    until(c, clock, T + 6)
    alive = c.conns[0].alive_at                          # ~T+5; then nothing comes and pings get no answer
    srv.pong = False
    until(c, clock, T + 2 * HELIUS_PING_S + 1)
    assert c.stats["reconnects"] == 1 and c.stats["frozen"] == 0
    c.files.flush()
    (win,) = saved(d, "windows")
    (gap,) = saved(d, "gaps")
    assert T + 5 <= alive <= T + 5.5 and win["end"] == "drop" and win["to"] == alive     # not T+120 (noticed)
    assert gap["from"] == alive and gap["to"] >= T + 2 * HELIUS_PING_S and "ping" in gap["why"]


def test_a_pc_sleep_ends_windows_before_the_sleep():
    d, clock, tracker, srv, c, logs = mk()
    coin(tracker, MINT, T - 50)                          # its 10 minutes end during the sleep
    until(c, clock, T + 20)
    coin(tracker, MINT2, T + 20)                         # this one still has minutes left on waking
    srv.notify(MINT, BUY)
    until(c, clock, T + 30)
    alive = c.conns[0].alive_at                          # the trade, then MINT2's subscribe answer
    assert T + 20 <= alive <= T + 23 and c.watch[MINT2]["from"] <= alive
    clock.t = T + 600                                    # the PC sleeps between two turns of the loop
    until(c, clock, T + 610)
    assert c.stats["frozen"] == 1 and c.stats["reconnects"] == 1 and any("clock jumped" in l for l in logs)
    assert MINT not in c.watch and c.watch[MINT2]["sub"] is not None and c.watch[MINT2]["from"] > T + 600
    c.stop(clock.t, "test")
    wins = {(w["mint"], w["end"]): w for w in saved(d, "windows")}
    assert set(wins) == {(MINT, "drop"), (MINT2, "drop"), (MINT2, "stop")}     # no "done" window across the sleep
    assert wins[(MINT, "drop")]["to"] == wins[(MINT2, "drop")]["to"] == alive
    (gap,) = saved(d, "gaps")
    assert gap["from"] == alive and gap["to"] >= T + 600 and "asleep" in gap["why"]


def test_a_sleep_while_waiting_and_a_message_read_on_waking():
    d, clock, tracker, srv, c, logs = mk()
    coin(tracker, MINT, T)
    until(c, clock, T + 20)
    alive = c.conns[0].alive_at                          # the subscribe answer
    srv.freeze = 300                                     # the PC sleeps inside the wait for a message...
    srv.notify(MINT, BUY)                                # ...and one that was on its way is read on waking
    until(c, clock, T + 330)
    assert c.stats["frozen"] == 1 and c.stats["trades"] == 0 and c.stats["late"] == 1
    c.stop(clock.t, "test")
    wins = saved(d, "windows")
    assert wins[0]["end"] == "drop" and wins[0]["to"] == alive < T + 2
    assert saved(d, "gaps")[0]["from"] == alive


def test_a_slow_connect_is_not_a_sleep():
    d, clock, tracker, srv, c, logs = mk()
    srv.connect_delay = 18                               # the library waits up to 20 s for a connection
    srv.refuse = 1
    coin(tracker, MINT, T)
    until(c, clock, T + 50)
    assert len(srv.urls) == 2 and c.stats["frozen"] == 0 and c.stats["reconnects"] == 0
    assert c.watch[MINT]["sub"] is not None


# ---------------------------------------------------------------- credits
def test_stops_itself_at_the_credit_budget():
    d, clock, tracker, srv, c, logs = mk(budget=1000)
    c.usage.add(T, nbytes=49_999_000)                   # 999.98 credits used earlier this month
    coin(tracker, MINT, T)
    until(c, clock, T + 3)
    assert c.stopped is None
    srv.notify(MINT, BUY)
    until(c, clock, T + 10)
    assert c.stopped and "budget" in c.stopped and c.conns[0].ws is None and srv.conns[0].closed
    assert c.usage.credits(clock.t) >= 1000
    u = json.loads((d / "helius-test" / "usage.json").read_text(encoding="utf-8"))
    month = u["months"]["2026-10"]
    assert month["bytes"] >= 50_000_000 and month["calls"] == 0
    assert saved(d, "windows")[0]["end"] == "stop"
    out = io.StringIO()
    with contextlib.redirect_stdout(out):                # the next start refuses: this month is spent
        assert tf.run(KEY, 1, budget=1000, out_dir=d / "helius-test", db_path=d / "v1" / "tracker.db",
                      connect=srv.connect, clock=clock, sleep=clock.sleep, log=logs.append) == 2
    assert "already" in out.getvalue() and len(srv.conns) == 1


def test_counts_bytes_both_ways_by_month():
    d = pathlib.Path(tempfile.mkdtemp())
    u = tf.Usage(d / "usage.json")
    oct_, nov = 1792372570.0, 1793600000.0               # 19 Oct, 3 Nov
    u.add(oct_, nbytes=2_500_000)
    u.add(oct_, calls=3)
    u.add(nov, nbytes=1_000_000)
    assert u.credits(oct_) == 2.5 * 20 + 3 and u.credits(nov) == 20
    u.save(nov)
    again = tf.Usage(d / "usage.json")
    assert again.credits(oct_) == 53 and again.credits(nov) == 20
    (d / "usage.json").write_text("{broken", encoding="utf-8")
    try:
        tf.Usage(d / "usage.json")
        assert False, "a broken usage file must stop the start"
    except ValueError:
        pass
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert tf.run(KEY, 1, out_dir=d, db_path=d / "none.db", connect=None) == 2
    assert "nothing was started" in out.getvalue()


def test_sent_requests_count_too_and_stats_are_written():
    d, clock, tracker, srv, c, logs = mk()
    coin(tracker, MINT, T)
    until(c, clock, T + 61)
    assert c.stats["sent_bytes"] > 50 and c.credits_run() > 0
    lines = [json.loads(l) for l in (d / "helius-test" / "stats.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2 and lines[0]["run"] == lines[1]["run"] == c.start
    assert lines[1]["watched"] == 1 and lines[1]["streaming"] == 1 and lines[1]["credits_run"] > 0
    assert (d / "helius-test" / "RUNNING").exists()
    c.stop(clock.t, "test")
    assert not (d / "helius-test" / "RUNNING").exists()


# ---------------------------------------------------------------- the commands
def test_run_is_off_by_default_and_checks_its_inputs():
    assert tf.HELIUS_TEST_ON is False
    out = io.StringIO()
    old_key = tf.HELIUS_KEY_FILE
    tf.HELIUS_KEY_FILE = pathlib.Path(tempfile.mkdtemp()) / "missing.txt"
    try:
        with contextlib.redirect_stdout(out):
            assert tf.main(["run", "--hours", "1"]) == 2
        assert "switched off" in out.getvalue()
        tf.HELIUS_TEST_ON = True
        with contextlib.redirect_stdout(out):
            assert tf.main(["run", "--hours", "500"]) == 2
            assert tf.main(["run", "--hours", "1"]) == 2       # no key file
            assert tf.main(["check"]) == 2
        assert "--hours must be" in out.getvalue() and "No usable Helius key" in out.getvalue()
    finally:
        tf.HELIUS_TEST_ON = False
        tf.HELIUS_KEY_FILE = old_key


def test_check_is_one_call_and_scrubs_errors():
    d = pathlib.Path(tempfile.mkdtemp())
    asked = []

    class R:
        def __init__(self, code, body):
            self.status_code, self.body = code, body

        def json(self):
            return self.body

    def ok(url, json=None, timeout=None):
        asked.append((url, json))
        return R(200, {"jsonrpc": "2.0", "result": "ok", "id": 1})

    def boom(url, json=None, timeout=None):
        raise OSError(f"Max retries exceeded with url: /?api-key={KEY} (Caused by timeout)")

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert tf.check(KEY, out_dir=d, post=ok) == 0
        assert tf.check(KEY, out_dir=d, post=boom) == 1
        assert tf.check(KEY, out_dir=d, post=lambda *a, **k: R(401, {"error": "bad key " + KEY})) == 1
    assert asked == [(f"https://mainnet.helius-rpc.com/?api-key={KEY}",
                      {"jsonrpc": "2.0", "id": 1, "method": "getHealth"})]
    text = out.getvalue()
    assert "answered: ok" in text and KEY not in text and "HTTP 401" in text
    assert tf.Usage(d / "usage.json").data["months"]


def test_run_end_to_end_and_the_lock():
    d, clock, tracker, srv, c, logs = mk()
    coin(tracker, MINT, T)
    out_dir = d / "helius-test"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "RUNNING").write_text("x", encoding="utf-8")
    os.utime(out_dir / "RUNNING", (T - 200, T - 200))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert tf.run(KEY, 0.01, out_dir=out_dir, db_path=d / "v1" / "tracker.db", connect=srv.connect,
                      clock=lambda: T - 100, sleep=clock.sleep, log=logs.append) == 2
    assert "Another collector" in out.getvalue()
    (out_dir / "STOP").write_text("", encoding="utf-8")     # left over from an earlier stop
    assert tf.run(KEY, 0.01, out_dir=out_dir, db_path=d / "v1" / "tracker.db", connect=srv.connect,
                  clock=clock, sleep=clock.sleep, log=logs.append) == 0        # stale lock: runs, 36 s
    assert any("stopped (time is up)" in l for l in logs) and not (out_dir / "RUNNING").exists()
    assert srv.methods("logsSubscribe") and saved(d, "windows")[0]["end"] == "stop"
    assert all(KEY not in l for l in logs)


def test_stop_file_stops_it():
    d, clock, tracker, srv, c, logs = mk()
    until(c, clock, T + 5)
    (d / "helius-test" / "STOP").write_text("", encoding="utf-8")
    until(c, clock, T + 10)
    assert c.stopped == "STOP file" and not (d / "helius-test" / "STOP").exists()


def test_the_real_websocket_library_against_a_local_stand_in():
    """The real client (ws_connect) against a local server that answers like Helius: subscribe, a trade, a pong,
    unsubscribe, then the server goes away. Localhost only, no Helius."""
    import socket
    import time
    from websockets.sync.server import serve
    got, asked = [], []

    def handler(ws):
        for text in ws:
            d = json.loads(text)
            asked.append((d["method"], d["params"]))
            if d["method"] == "logsSubscribe":
                ws.send(json.dumps({"jsonrpc": "2.0", "result": 7, "id": d["id"]}))
                ws.send(json.dumps({**BUY, "params": {**BUY["params"], "subscription": 7}}))
            elif d["method"] == "logsUnsubscribe":
                ws.send(json.dumps({"jsonrpc": "2.0", "result": True, "id": d["id"]}))
                ws.close()

    sock = socket.create_server(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = serve(handler, sock=sock)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        d = pathlib.Path(tempfile.mkdtemp())
        tracker = Store(d / "v1")
        tracker.add_coin({"mint": MINT, "created": time.time(), "instant": 0})
        logs = []

        def connect(url):
            got.append(url)
            return tf.ws_connect(f"ws://127.0.0.1:{port}/?" + url.split("?", 1)[1])

        c = tf.Collector(KEY, tf.CoinSource(d / "v1" / "tracker.db", log=logs.append), connect,
                         out_dir=d / "helius-test", log=logs.append)
        c.until = time.time() + 20
        end = time.time() + 10
        while c.stats["trades"] < 1 and time.time() < end:
            c.step()
        assert c.stats["trades"] == 1 and c.watch[MINT]["sub"] == 7
        conn = c.conns[0]
        c._ping(conn, time.time())
        assert conn.pong.wait(5)                          # the library answers our minute ping
        c._end(MINT, time.time(), "done")                 # its 10 minutes are over: unsubscribe
        end = time.time() + 10
        while c.stats["reconnects"] < 1 and time.time() < end:
            c.step()                                      # the stand-in then closes: seen as a drop
        assert asked == [("logsSubscribe", [{"mentions": [MINT]}, {"commitment": "confirmed"}]),
                         ("logsUnsubscribe", [7])]
        assert c.stats["reconnects"] == 1 and all(KEY not in l for l in logs) and KEY in got[0]
        c.stop(time.time(), "test")
        assert saved(d, "livetrades")[0]["new"][0][1] == "AqYkxcgQY2NpyY76e91ePbaH7yP5FXFDgvjd2cJAUPwV"
    finally:
        server.shutdown()


def test_reads_the_tracker_db_read_only():
    d, clock, tracker, srv, c, logs = mk()
    src = c.coins
    coin(tracker, MINT, T - 10)
    coin(tracker, MINT2, T - 100)                        # too old to be read at all
    assert src.new(T) == [(MINT, T - 10, False)] and src.new(T + 1) == []
    coin(tracker, "LATE1", T - 8)                        # inserted a little out of order
    assert src.new(T + 2) == [("LATE1", T - 8, False)]
    try:
        src.db.execute("UPDATE coins SET dead=1")
        assert False, "the collector must not be able to write"
    except sqlite3.OperationalError:
        pass
    gone = tf.CoinSource(d / "nowhere" / "tracker.db", log=logs.append)
    assert gone.new(T) == [] and gone.new(T + 1) == [] and sum("can't read tracker.db" in l for l in logs) == 1


run(globals())
