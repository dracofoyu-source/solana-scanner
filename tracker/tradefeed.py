"""Helius live trade-feed TEST collector -- switched off (config HELIUS_TEST_ON); nothing in the tracker starts it.

Every new pump.fun coin the tracker records is streamed for its first 10 minutes through Helius's standard websockets
(logsSubscribe {"mentions": [mint]}, one subscription per coin, commitment "confirmed"). pump.fun's TradeEvent is
decoded from each transaction's "Program data:" log line into the same row as the tracker's downloads
[ts, wallet, side, sol, tokens, price_sol, program, slot_key] and saved in this collector's OWN folder
(data/helius-test/livetrades/<day>.jsonl.gz), with the minutes each coin was really streamed (windows/<day>.jsonl.gz)
and the stretches when a connection was dead (gaps/<day>.jsonl.gz: from its last sign of life to the moment the loss
was noticed, a PC sleep included), so tools/helius_compare.py can check it against the tracker's 10-minute pump.fun
downloads (the 2-3 day side-by-side test of research/live-trade-feed.md). Reads tracker.db read-only; never trades;
needs no tracker restart.

    python -m tracker.tradefeed check            one getHealth call (1 credit): does the key work?
    python -m tracker.tradefeed run --hours 48   collect for 48 hours; stop early with Ctrl+C or a file
                                                 data/helius-test/STOP

Credits: Helius bills streaming at 20 credits per MB of messages (uncompressed). Every byte is counted; this month's
estimate is kept in usage.json, so the budget (HELIUS_CREDIT_BUDGET, below the free plan's 1,000,000) holds across
runs, and the collector stops itself when the estimate reaches it.
The key is read from secrets/helius_key.txt at run time and is never printed or logged: every error text is scrubbed.
"""
import argparse
import base64
import collections
import gzip
import itertools
import json
import logging
import os
import re
import sqlite3
import struct
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from tracker.config import (DB_PATH, FLUSH_S, HELIUS_BACKOFF_S, HELIUS_CREDIT_BUDGET, HELIUS_CREDITS_PER_CALL,
                            HELIUS_CREDITS_PER_MB, HELIUS_DIR, HELIUS_JOIN_MAX_S, HELIUS_KEY_FILE,
                            HELIUS_MAX_CONNECTIONS, HELIUS_MAX_HOURS, HELIUS_MAX_SUBS, HELIUS_PING_S, HELIUS_POLL_S,
                            HELIUS_REQ_PER_S, HELIUS_RPC, HELIUS_SKIP_INSTANT, HELIUS_TEST_ON, HELIUS_WATCH_S,
                            HELIUS_WS)

PUMP = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"     # pump.fun bonding-curve program
TRADE_EVENT = bytes.fromhex("bddb7fd34ee661ee")         # the 8-byte id that starts pump.fun's TradeEvent
TRADE_MIN_LEN = 113                                     # mint .. virtual token reserves: the fields read here
B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
INVOKE = re.compile(r"^Program (\w+) invoke \[\d+\]$")
DONE = re.compile(r"^Program (\w+) (success|failed)")
KEY_RE = re.compile(r"api-key=[^&\s'\"<>]*", re.I)
KEY_OK = re.compile(r"[A-Za-z0-9_-]{8,128}")
TICK_S = 0.25              # longest wait for a message before the housekeeping runs again
STATS_EVERY_S = 60         # a counters line in stats.jsonl, usage.json saved, the RUNNING file touched
STATUS_EVERY_S = 600       # a plain-words status line on screen
LOCK_FRESH_S = 180         # a RUNNING file touched this recently = another collector is running
RECENT_MAX = 20000         # (mint, signature) pairs remembered so a repeated message is saved once
FROZEN_S = 15              # the clock jumped this much between two loop readings: the PC slept (or the process froze)


def log(msg):
    print(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


# ---------------------------------------------------------------- the key
def read_key(path=HELIUS_KEY_FILE):
    """The Helius key from the owner's file: the bare key, or a whole URL with api-key=. None if missing or odd."""
    try:
        text = Path(path).read_text(encoding="utf-8-sig").strip()
    except OSError:
        return None
    m = KEY_RE.search(text)
    key = m.group(0)[len("api-key="):] if m else text
    return key if KEY_OK.fullmatch(key) else None


def scrub(text, key=None):
    """Any text that may hold the key (an error message with the URL in it) -> the same text without it."""
    text = str(text)
    if key:
        text = text.replace(key, "***")
    return KEY_RE.sub("api-key=***", text)


def _err(e, key):
    return f"{type(e).__name__}: {scrub(e, key)[:200]}"


# ---------------------------------------------------------------- decoding
def b58(b):
    n = int.from_bytes(b, "big")
    s = ""
    while n:
        n, r = divmod(n, 58)
        s = B58[r] + s
    return "1" * (len(b) - len(b.lstrip(b"\0"))) + s


def decode_trade(raw):
    """pump.fun TradeEvent bytes -> dict, or None (not one, too short, odd values). Front fields, stable since 2024 and
    checked 18 Oct against pump.fun's own trade list (SOL, tokens, price, wallet and time all equal): mint 8-40,
    SOL u64, tokens u64, is_buy u8, user 57-89, timestamp i64, virtual SOL / token reserves u64 (after the trade)."""
    if len(raw) < TRADE_MIN_LEN or raw[:8] != TRADE_EVENT or raw[56] > 1:
        return None
    sol, tok = struct.unpack_from("<QQ", raw, 40)
    ts, vsol, vtok = struct.unpack_from("<qQQ", raw, 89)
    if ts <= 0 or not vtok:
        return None
    return {"mint": b58(raw[8:40]), "side": "b" if raw[56] else "s", "sol": sol / 1e9, "tokens": tok / 1e6,
            "wallet": b58(raw[57:89]), "ts": ts, "price_sol": (vsol / 1e9) / (vtok / 1e6)}


def trades_in_logs(logs):
    """(TradeEvents logged by the pump.fun program itself, undecodable lines, logs cut short?).

    A "Program data:" line belongs to the program on top of the call stack; the same bytes logged by any other program
    are ignored (anyone can log a fake TradeEvent that mentions a coin)."""
    stack, out, bad, cut = [], [], 0, False
    for line in logs or ():
        if not isinstance(line, str):
            continue
        if line.startswith("Program data: "):
            if not stack or stack[-1] != PUMP:
                continue
            try:
                raw = base64.b64decode(line[14:], validate=True)
            except ValueError:
                bad += 1
                continue
            if raw[:8] != TRADE_EVENT:
                continue                                # pump.fun's other events (create, complete, ...)
            t = decode_trade(raw)
            if t is None:
                bad += 1
            else:
                out.append(t)
            continue
        m = INVOKE.match(line)
        if m:
            stack.append(m.group(1))
        elif DONE.match(line):
            if stack:
                stack.pop()
        elif "truncated" in line.lower():
            cut = True
    return out, bad, cut


# ---------------------------------------------------------------- files
class DayFiles:
    """Buffered gzip JSONL day files (UTC), one gzip member per flush -- the same format as the tracker's."""

    def __init__(self, root):
        self.root = Path(root)
        self.buf = {}

    def append(self, kind, obj, ts):
        day = datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")
        self.buf.setdefault(self.root / kind / f"{day}.jsonl.gz", []).append(
            json.dumps(obj, separators=(",", ":")) + "\n")

    def flush(self):
        items, self.buf = self.buf, {}
        for path, lines in items.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            with gzip.open(path, "at", encoding="utf-8") as f:
                f.writelines(lines)


class Usage:
    """This month's (UTC) estimated Helius credits, kept in usage.json so the budget holds across runs. An unreadable
    file stops the start (starting again from 0 could overspend)."""

    def __init__(self, path):
        self.path = Path(path)
        self.data = {"months": {}}
        if self.path.exists():
            d = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(d, dict) or not isinstance(d.get("months"), dict):
                raise ValueError("usage.json has an odd shape")
            self.data = d

    def _month(self, now):
        m = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m")
        return self.data["months"].setdefault(m, {"bytes": 0, "calls": 0})

    def add(self, now, nbytes=0, calls=0):
        m = self._month(now)
        m["bytes"] += nbytes
        m["calls"] += calls

    def credits(self, now):
        m = self._month(now)
        return m["bytes"] / 1e6 * HELIUS_CREDITS_PER_MB + m["calls"] * HELIUS_CREDITS_PER_CALL

    def save(self, now):
        self.data["updated"] = now
        tmp = self.path.with_suffix(".tmp")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(self.data, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)


# ---------------------------------------------------------------- new coins (read-only)
class CoinSource:
    """New coins from the LIVE tracker.db, opened read-only: the tracker keeps writing, this never does."""

    def __init__(self, db_path=DB_PATH, log=log):
        self.path, self.log = Path(db_path), log
        self.db = None
        self.last = None                                # newest `created` seen so far
        self.seen = collections.OrderedDict()
        self.failing = 0

    def _open(self):
        uri = "file:" + quote(self.path.as_posix(), safe="/:") + "?mode=ro"
        db = sqlite3.connect(uri, uri=True, timeout=5, check_same_thread=False)
        db.execute("PRAGMA query_only=1")
        return db

    def new(self, now):
        """[(mint, created, instant)] of coins not handed out before, oldest first."""
        since = (self.last if self.last is not None else now - HELIUS_JOIN_MAX_S) - 5   # 5 s: a late insert
        try:
            if self.db is None:
                self.db = self._open()
            rows = self.db.execute("SELECT mint, created, instant FROM coins WHERE created > ? ORDER BY created "
                                   "LIMIT 2000", (since,)).fetchall()
        except sqlite3.Error as e:
            self.failing += 1
            if self.failing == 1:
                self.log(f"tradefeed: can't read tracker.db ({type(e).__name__}: {str(e)[:120]}); trying again")
            if self.db is not None:
                try:
                    self.db.close()
                except sqlite3.Error:
                    pass
            self.db = None
            return []
        self.failing = 0
        out = []
        for mint, created, instant in rows:
            if created is None:
                continue
            self.last = created if self.last is None else max(self.last, created)
            if mint in self.seen:
                continue
            self.seen[mint] = None
            out.append((mint, created, bool(instant)))
        while len(self.seen) > 5000:
            self.seen.popitem(last=False)
        return out


# ---------------------------------------------------------------- the collector
class Conn:
    """One websocket slot and its subscriptions."""

    def __init__(self, slot):
        self.slot = slot
        self.ws = None
        self.pending = {}                   # request id -> ("sub", mint) / ("unsub", None)
        self.subs = {}                      # subscription id -> mint
        self.count = 0                      # coins on this connection (subscribed or asked for)
        self.next_try = 0.0
        self.backoff = HELIUS_BACKOFF_S[0]
        self.pong = None                    # the last ping's answer (a threading.Event)
        self.last_ping = 0.0
        self.alive_at = 0.0                 # last sign of life: opened, a message read, or an answered ping's time


class Collector:
    def __init__(self, key, coins, connect, out_dir=HELIUS_DIR, usage=None, clock=time.time, sleep=time.sleep,
                 log=log, budget=HELIUS_CREDIT_BUDGET, max_connections=HELIUS_MAX_CONNECTIONS,
                 max_subs=HELIUS_MAX_SUBS):
        self.key, self.coins, self.connect = key, coins, connect
        self.out = Path(out_dir)
        self.files = DayFiles(self.out)
        self.usage = usage if usage is not None else Usage(self.out / "usage.json")
        self.clock, self.sleep, self._log = clock, sleep, log
        self.budget, self.max_subs = budget, max_subs
        self.conns = [Conn(i) for i in range(max_connections)]
        self.watch = {}                     # mint -> {"created", "conn", "sub", "from"}
        self.want = {}                      # mint -> created: waiting for a subscription (youngest first)
        self.unsubs = collections.deque()   # (conn, ws, subscription id) to send
        self.sent = collections.deque()     # times of recent requests (the per-second limit)
        self.ids = itertools.count(1)
        self.stats = collections.Counter()
        self.lags = collections.deque(maxlen=5000)
        self.recent = collections.OrderedDict()
        self.slot_seq = collections.OrderedDict()
        self.start = clock()
        self.until = None
        self.stopped = None
        self.last_poll = self.last_flush = self.last_stats = 0.0
        self.last_status = self.start
        self.last_now = None                # the loop's last clock reading (a big jump = the PC slept)

    def say(self, msg):
        self._log(scrub(msg, self.key))

    # -------------------------------------------------------------- the loop
    def run(self, until):
        """Collect until `until` (or the STOP file, the budget, Ctrl+C). Returns the reason it stopped."""
        self.until = until
        self.say(f"tradefeed: started; until {datetime.fromtimestamp(until).strftime('%Y-%m-%d %H:%M')}, "
                 f"{self.usage.credits(self.start):,.0f} of the {self.budget:,} credit budget used this month")
        try:
            while self.stopped is None:
                self.step()
        except KeyboardInterrupt:
            self.stop(self.clock(), "Ctrl+C")
        except Exception as e:  # noqa: BLE001 -- stop cleanly (files flushed, usage saved) on anything unexpected
            self.stop(self.clock(), f"error {_err(e, self.key)}")
        return self.stopped

    def step(self):
        now = self._now()                               # first: a wake-up must not end windows at the wake-up time
        self._housekeeping(now)
        if self.stopped is not None:
            return
        self._connect_due(now)
        self._send_requests(now)
        self._receive()

    def _now(self):
        """The clock. A jump of over FROZEN_S since the last reading means the PC slept (or the process froze):
        nothing was received meanwhile, so every open connection is let go as of the last reading."""
        now = self.clock()
        prev, self.last_now = self.last_now, now
        if prev is not None and now - prev > FROZEN_S:
            self.stats["frozen"] += 1
            self.say(f"tradefeed: the clock jumped {now - prev:,.0f} s (the PC slept?); reconnecting")
            for c in self.conns:
                if c.ws is not None:
                    self._drop(c, now, f"asleep for {now - prev:,.0f} s", before=prev)
        return now

    def _waited(self):
        """The clock after a call that may rightly block for a while (opening or closing a connection): not a freeze."""
        self.last_now = self.clock()
        return self.last_now

    def _housekeeping(self, now):
        if self.until is not None and now >= self.until:
            return self.stop(now, "time is up")
        if now - self.last_poll >= HELIUS_POLL_S:
            self.last_poll = now
            stop = self.out / "STOP"
            if stop.exists():
                try:
                    stop.unlink()
                except OSError:
                    pass
                return self.stop(now, "STOP file")
            for mint, created, instant in self.coins.new(now):
                self._add(mint, created, instant, now)
        for mint, w in list(self.watch.items()):
            if now >= w["created"] + HELIUS_WATCH_S:
                self._end(mint, now, "done")
        for c in self.conns:
            if c.ws is not None and now - c.last_ping >= HELIUS_PING_S:
                self._ping(c, now)
        if now - self.last_flush >= FLUSH_S:
            self.last_flush = now
            self.files.flush()
        if now - self.last_stats >= STATS_EVERY_S:
            self.last_stats = now
            self._write_stats(now)
        if now - self.last_status >= STATUS_EVERY_S:
            self.last_status = now
            self.say(self.status(now))

    # -------------------------------------------------------------- coins in and out
    def _add(self, mint, created, instant, now):
        if mint in self.watch:
            return
        if instant and HELIUS_SKIP_INSTANT:
            self.stats["skipped_instant"] += 1
            return
        if now - created > HELIUS_JOIN_MAX_S:
            self.stats["skipped_old"] += 1
            return
        self.watch[mint] = {"created": created, "conn": None, "sub": None, "from": None}
        self.want[mint] = created
        self.stats["coins"] += 1

    def _window(self, mint, w, to, end):
        if w["from"] is not None:
            self.files.append("windows", {"mint": mint, "created": w["created"], "from": w["from"],
                                          "to": max(to, w["from"]), "end": end}, to)

    def _end(self, mint, now, end):
        """The coin's watch is over (10 minutes, or the stop): its streamed window is saved, its subscription
        dropped."""
        w = self.watch.pop(mint)
        self.want.pop(mint, None)
        c = w["conn"]
        if c is not None:
            c.count -= 1
            if w["sub"] is not None:
                c.subs.pop(w["sub"], None)
                self.unsubs.append((c, c.ws, w["sub"]))
        self._window(mint, w, now, end)

    # -------------------------------------------------------------- connections
    def _need_more(self):
        """Open another connection only when every open one is full and coins are waiting."""
        open_ = [c for c in self.conns if c.ws is not None]
        return bool(self.want) and bool(open_) and all(c.count >= self.max_subs for c in open_)

    def _connect_due(self, now):
        for c in self.conns:
            if c.ws is not None or now < c.next_try or (c.slot > 0 and not self._need_more()):
                continue
            try:
                c.ws = self.connect(HELIUS_WS.format(key=self.key))
            except Exception as e:  # noqa: BLE001 -- refused, offline, timeout: wait and try again
                now = self._waited()
                c.next_try = now + c.backoff
                self.say(f"tradefeed: can't connect ({_err(e, self.key)}); trying again in {c.backoff:.0f}s")
                c.backoff = min(c.backoff * 2, HELIUS_BACKOFF_S[1])
                continue
            now = self._waited()
            c.last_ping = c.alive_at = now
            c.pong = None
            self.stats["connects"] += 1
            if self.stats["connects"] > 1:
                self.say(f"tradefeed: connected again (connection {c.slot + 1})")

    def _alive_at(self, c):
        """The last time the connection surely worked: opened, a message read, or a ping sent that was answered."""
        if c.pong is not None and c.pong.is_set():
            return max(c.alive_at, c.last_ping)
        return c.alive_at

    def _drop(self, c, now, why, before=None):
        """A connection died. It may have been dead for a while (a silent link is noticed at the second unanswered
        ping; a PC sleep only on waking), so its coins' windows end at its last sign of life, not now, and the stretch
        in between is saved as a gap. The coins wait for a new subscription."""
        self.stats["reconnects"] += 1
        self.say(f"tradefeed: connection {c.slot + 1} lost ({why}); reconnecting in {c.backoff:.0f}s")
        alive = min(self._alive_at(c), now if before is None else before)
        for sid, mint in c.subs.items():
            w = self.watch.get(mint)
            if w is not None:
                self._window(mint, w, alive, "drop")
        self.files.append("gaps", {"from": alive, "to": now, "conn": c.slot + 1, "why": scrub(why, self.key)[:200]},
                          now)
        for mint, w in self.watch.items():
            if w["conn"] is c:
                w.update(conn=None, sub=None)
                w["from"] = None
                self.want[mint] = w["created"]
        try:
            c.ws.close()
        except Exception:  # noqa: BLE001
            pass
        self._waited()                                  # closing a dead link can take a few seconds
        c.ws, c.pending, c.subs, c.count, c.pong = None, {}, {}, 0, None
        c.next_try = now + c.backoff
        c.backoff = min(c.backoff * 2, HELIUS_BACKOFF_S[1])

    def _ping(self, c, now):
        if c.pong is not None:
            if not c.pong.is_set():
                return self._drop(c, now, "no answer to the last ping")
            c.alive_at = max(c.alive_at, c.last_ping)   # the last ping was answered: alive when it was sent
        try:
            c.pong = c.ws.ping()
        except Exception as e:  # noqa: BLE001
            return self._drop(c, now, _err(e, self.key))
        c.last_ping = now

    def _send(self, c, obj, now):
        text = json.dumps(obj, separators=(",", ":"))
        try:
            c.ws.send(text)
        except Exception as e:  # noqa: BLE001
            self._drop(c, now, _err(e, self.key))
            return False
        self.sent.append(now)
        self.stats["sent_bytes"] += len(text)
        self.usage.add(now, nbytes=len(text))
        return True

    def _send_requests(self, now):
        while self.sent and now - self.sent[0] >= 1:
            self.sent.popleft()
        while self.unsubs and len(self.sent) < HELIUS_REQ_PER_S:
            c, ws, sid = self.unsubs.popleft()
            if c.ws is None or c.ws is not ws:
                continue                                # that connection is gone, and its subscriptions with it
            rid = next(self.ids)
            if self._send(c, {"jsonrpc": "2.0", "id": rid, "method": "logsUnsubscribe", "params": [sid]}, now):
                c.pending[rid] = ("unsub", None)
        while self.want and len(self.sent) < HELIUS_REQ_PER_S:
            mint = max(self.want, key=self.want.get)    # youngest first: it has the most minutes left
            room = [c for c in self.conns if c.ws is not None and c.count < self.max_subs]
            if not room:
                if self._need_more() and any(c.ws is None for c in self.conns):
                    break                               # another connection is on its way
                if any(c.ws is not None for c in self.conns):
                    self.stats["skipped_full"] += 1     # every connection is at its limit
                    self.watch.pop(mint, None)
                    self.want.pop(mint)
                    continue
                break                                   # no connection right now: wait for the reconnect
            c = min(room, key=lambda x: x.count)
            rid = next(self.ids)
            if not self._send(c, {"jsonrpc": "2.0", "id": rid, "method": "logsSubscribe",
                                  "params": [{"mentions": [mint]}, {"commitment": "confirmed"}]}, now):
                continue
            self.want.pop(mint)
            c.pending[rid] = ("sub", mint)
            c.count += 1
            self.watch[mint]["conn"] = c

    # -------------------------------------------------------------- receiving
    def _receive(self):
        open_ = [c for c in self.conns if c.ws is not None]
        if not open_:
            self.sleep(TICK_S)
            return
        wait = TICK_S / len(open_)
        for c in open_:
            for i in range(500):                        # the first waits a little, the rest only drain
                if c.ws is None:
                    break
                try:
                    text = c.ws.recv(timeout=wait if i == 0 else 0)
                except TimeoutError:
                    self._now()                         # the PC may have slept while this waited
                    break
                except Exception as e:  # noqa: BLE001 -- closed, reset: reconnect
                    now = self._now()
                    if c.ws is not None:                # (not already let go as asleep)
                        self._drop(c, now, _err(e, self.key))
                    break
                # read just after a sleep: the connection is let go first, so this only counts (bytes, "late")
                self.handle(c, text, self._now())
                if self.stopped is not None:
                    return

    def handle(self, c, text, now):
        size = len(text.encode("utf-8")) if isinstance(text, str) else len(text)
        c.alive_at = max(c.alive_at, now)
        self.stats["msgs"] += 1
        self.stats["bytes"] += size
        self.usage.add(now, nbytes=size)
        if self.usage.credits(now) >= self.budget:
            self.stop(now, f"the credit budget ({self.budget:,}) is reached")
            return
        try:
            d = json.loads(text)
        except ValueError:
            self.stats["bad_msgs"] += 1
            return
        if not isinstance(d, dict):
            self.stats["bad_msgs"] += 1
            return
        rid = d.get("id")
        if rid is not None and rid in c.pending:
            return self._reply(c, c.pending.pop(rid), d, now)
        if d.get("method") != "logsNotification":
            self.stats["other_msgs"] += 1
            return
        try:
            p = d["params"]
            sid, res = p["subscription"], p["result"]
            slot, v = res["context"]["slot"], res["value"]
            sig, logs, err = v.get("signature"), v.get("logs"), v.get("err")
        except (KeyError, TypeError, AttributeError):
            self.stats["bad_msgs"] += 1
            return
        mint = c.subs.get(sid)
        if mint is None:
            self.stats["late"] += 1                     # after its unsubscribe, or from a dropped subscription
            return
        if err is not None:
            self.stats["failed_tx"] += 1
            return
        found, bad, cut = trades_in_logs(logs)
        self.stats["bad"] += bad
        self.stats["truncated"] += cut
        mine = [t for t in found if t["mint"] == mint]
        self.stats["other_mint"] += len(found) - len(mine)
        if not mine:
            self.stats["no_trade"] += 1
            return
        if (mint, sig) in self.recent:
            self.stats["repeats"] += 1
            return
        self.recent[(mint, sig)] = None
        while len(self.recent) > RECENT_MAX:
            self.recent.popitem(last=False)
        rows = []
        for t in mine:
            rows.append([t["ts"], t["wallet"], t["side"], t["sol"], t["tokens"], t["price_sol"], "c",
                         self._slot_key(slot)])
            self.lags.append(now - t["ts"])
        self.stats["trades"] += len(rows)
        self.files.append("livetrades", {"mint": mint, "seen": now, "slot": slot, "sig": sig, "new": rows}, now)

    def _slot_key(self, slot):
        """The tracker's order key: slot + 6-digit position in the block. The logs don't carry the position, so it
        is the arrival order inside the slot instead (trades of different slots still sort right)."""
        if not isinstance(slot, int) or slot < 0:
            return 0
        n = self.slot_seq.get(slot, 0)
        self.slot_seq[slot] = n + 1
        while len(self.slot_seq) > 5000:
            self.slot_seq.popitem(last=False)
        return slot * 1_000_000 + min(n, 999_999)

    def _reply(self, c, req, d, now):
        kind, mint = req
        if "error" in d or "result" not in d:
            self.stats["req_errors"] += 1
            if self.stats["req_errors"] <= 5:
                self.say(f"tradefeed: Helius refused a {kind}scribe: {str(d.get('error'))[:200]}")
            if kind == "sub":
                w = self.watch.get(mint)
                if w is not None and w["conn"] is c:
                    c.count -= 1
                    del self.watch[mint]                # not streamed: the compare leaves it out
            return
        if kind != "sub":
            return
        sid = d["result"]
        w = self.watch.get(mint)
        if w is None or w["conn"] is not c:
            self.unsubs.append((c, c.ws, sid))          # the coin's 10 minutes ended while it was being asked for
            return
        w["sub"], w["from"] = sid, now
        c.subs[sid] = mint
        c.backoff = HELIUS_BACKOFF_S[0]                 # a working connection: the next drop retries quickly
        self.stats["subs"] += 1

    # -------------------------------------------------------------- reporting and stopping
    def credits_run(self):
        return (self.stats["bytes"] + self.stats["sent_bytes"]) / 1e6 * HELIUS_CREDITS_PER_MB

    def _lag(self):
        lags = sorted(self.lags)
        return lags[len(lags) // 2] if lags else None

    def _write_stats(self, now):
        streaming = sum(1 for w in self.watch.values() if w["sub"] is not None)
        row = {"t": now, "run": self.start, "up_s": round(now - self.start, 1), "watched": len(self.watch),
               "streaming": streaming, **self.stats, "credits_run": round(self.credits_run(), 4),
               "credits_month": round(self.usage.credits(now), 4), "lag_median": self._lag()}
        try:
            self.out.mkdir(parents=True, exist_ok=True)
            with open(self.out / "stats.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
            self.usage.save(now)
            (self.out / "RUNNING").write_text(str(now), encoding="utf-8")
        except OSError as e:
            self.say(f"tradefeed: couldn't save counters ({_err(e, self.key)})")

    def status(self, now):
        s = self.stats
        lag = self._lag()
        return (f"tradefeed: {len(self.watch)} coins watched, {s['trades']:,} trades saved "
                f"({s['bad']} undecodable), {s['bytes'] / 1e6:,.1f} MB = {self.credits_run():,.0f} credits this run, "
                f"{self.usage.credits(now):,.0f} of {self.budget:,} this month, "
                f"arrival {'?' if lag is None else f'{lag:.1f}'} s after the block, {s['reconnects']} reconnects")

    def stop(self, now, why):
        if self.stopped is not None:
            return
        self.stopped = why
        for mint in list(self.watch):
            self._end(mint, now, "stop")
        for c in self.conns:
            if c.ws is not None:
                try:
                    c.ws.close()
                except Exception:  # noqa: BLE001
                    pass
                c.ws = None
        try:
            self.files.flush()
        except OSError as e:
            self.say(f"tradefeed: couldn't write the last trades ({_err(e, self.key)})")
        self._write_stats(now)
        try:
            (self.out / "RUNNING").unlink()
        except OSError:
            pass
        self.say(f"tradefeed: stopped ({why}). {self.status(now)[len('tradefeed: '):]}")


# ---------------------------------------------------------------- commands
def ws_connect(url):
    from websockets.sync.client import connect
    # our own ping each minute (ping_interval off); room for bursts of messages
    return connect(url, max_size=2 ** 24, max_queue=256, open_timeout=20, close_timeout=5, ping_interval=None)


def _quiet_libraries():
    """Library loggers could print a URL (with the key) at debug level: keep them quiet."""
    for name in ("websockets", "urllib3", "requests"):
        logging.getLogger(name).setLevel(logging.CRITICAL)


def check(key, out_dir=HELIUS_DIR, post=None, clock=time.time):
    """One getHealth call. Returns 0 when Helius answers "ok"."""
    if post is None:
        import requests
        post = requests.post
    usage = Usage(Path(out_dir) / "usage.json")
    now = clock()
    try:
        r = post(HELIUS_RPC.format(key=key), json={"jsonrpc": "2.0", "id": 1, "method": "getHealth"}, timeout=15)
        usage.add(now, calls=1)
        usage.save(now)
        body = r.json() if r.status_code == 200 else None
    except Exception as e:  # noqa: BLE001
        print(f"Helius check failed: {_err(e, key)}")
        return 1
    if body and body.get("result") == "ok":
        print(f"Helius answered: ok. This month's estimate: {usage.credits(now):,.0f} credits.")
        return 0
    print(f"Helius check failed: HTTP {r.status_code} {scrub(str(body), key)[:200]}")
    return 1


def run(key, hours, budget=HELIUS_CREDIT_BUDGET, out_dir=HELIUS_DIR, db_path=DB_PATH, connect=ws_connect,
        clock=time.time, sleep=time.sleep, log=log):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    lock = out / "RUNNING"
    now = clock()
    if lock.exists() and now - lock.stat().st_mtime < LOCK_FRESH_S:
        print(f"Another collector seems to be running ({lock} was touched under {LOCK_FRESH_S // 60} minutes ago). "
              f"If it isn't, delete that file and start again.")
        return 2
    try:
        usage = Usage(out / "usage.json")
    except ValueError as e:
        print(f"Can't read {out / 'usage.json'} ({e}); the budget can't be checked, so nothing was started.")
        return 2
    if usage.credits(now) >= budget:
        print(f"This month's estimate is already {usage.credits(now):,.0f} credits (budget {budget:,}): not started.")
        return 2
    lock.write_text(str(now), encoding="utf-8")
    try:
        (out / "STOP").unlink()                         # left over from an earlier stop: don't exit at once
    except FileNotFoundError:
        pass
    c = Collector(key, CoinSource(db_path, log=log), connect, out_dir=out, usage=usage, clock=clock, sleep=sleep,
                  log=log, budget=budget)
    why = c.run(now + hours * 3600)
    return 0 if why in ("time is up", "STOP file", "Ctrl+C") or why.startswith("the credit budget") else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m tracker.tradefeed",
                                 description="Helius live trade-feed TEST collector (spends Helius credits).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="collect live trades of new coins for H hours")
    r.add_argument("--hours", type=float, required=True)
    r.add_argument("--budget", type=int, default=HELIUS_CREDIT_BUDGET, help="stop at this month's credit estimate")
    sub.add_parser("check", help="one getHealth call (1 credit)")
    a = ap.parse_args(argv)
    _quiet_libraries()
    if a.cmd == "run":
        if not HELIUS_TEST_ON:
            print("The Helius test collector is switched off (HELIUS_TEST_ON = False in tracker/config.py). "
                  "It spends Helius credits, so it only runs once the owner switches it on.")
            return 2
        if not 0 < a.hours <= HELIUS_MAX_HOURS:
            print(f"--hours must be between 0 and {HELIUS_MAX_HOURS}.")
            return 2
    key = read_key(HELIUS_KEY_FILE)
    if key is None:
        print("No usable Helius key in secrets/helius_key.txt (put the key, or the whole URL with api-key=, there).")
        return 2
    try:
        if a.cmd == "check":
            return check(key)
        return run(key, a.hours, a.budget)
    except Exception as e:  # noqa: BLE001 -- never show a traceback that could hold the URL
        print(f"tradefeed stopped: {_err(e, key)}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
