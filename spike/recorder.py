"""Solana launch recorder -- SPIKE (started 14 Oct 2026, overnight, before the design is approved).

Purpose: start collecting the one kind of data that cannot be fetched later -- the list of every new pump.fun
coin as it launches -- plus a few cheap live snapshots, so the design can be based on real numbers.
Watch-only: no wallet, no keys, no money, no changes to Candle.

What it records (data/ folder, one file per UTC day):
  events/YYYY-MM-DD.jsonl.gz  every new coin + every graduation (PumpPortal websocket, free)
  dex/YYYY-MM-DD.jsonl.gz     DexScreener snapshot of each coin at fixed ages (1 min ... 24 h; dead coins stop at 1 h)
  trades/YYYY-MM-DD.jsonl.gz  the first hour of trades for coins still busy at 60 min (pump.fun swap-api)

Politeness budget (shared IP with Candle's bot): DexScreener <= 12 calls/min, pump.fun <= 60 calls/min
(its limit is 1,000/min). Plain python-requests user agent, never disguised.

Stop it: kill the pid in spike/recorder.pid. Delete everything it made: delete the data/ folder.
"""
import gzip
import heapq
import json
import os
import queue
import shutil
import sys
import threading
import time
from datetime import datetime, timezone

import requests
from websockets.sync.client import connect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
WS_URL = "wss://pumpportal.fun/api/data"
DEX_URL = "https://api.dexscreener.com/tokens/v1/solana/"
TRADES_URL = "https://swap-api.pump.fun/v2/coins/{mint}/trades"

CHECKPOINTS_MIN = [1, 3, 5, 10, 15, 30, 60, 120, 240, 480, 1440]
TRADES_AT_MIN = 60            # fetch the first hour of trades at this age...
TRADES_MIN_TXNS_H1 = 50       # ...only if DexScreener shows at least this many trades in the last hour
TRADES_MAX_PAGES = 40         # 100 trades a page -> at most 4,000 trades per coin (newest first!)
DEX_GAP_S = 4.0               # <= 15 calls/min (~40k launches/day x ~8 snapshots / 30 per call ~ 7.5/min)
BATCH_WAIT_S = 20             # a snapshot may wait up to this long so requests carry ~30 coins, not ~5
DEAD_TXNS_H1 = 5              # at 60 min, fewer trades than this in the last hour = dead: no later snapshots
FLUSH_S = 20                  # buffered gzip writes: at most this many seconds of data lost on a crash
PUMP_GAP_S = 3.0              # <= 20 calls/min: pump.fun's Cloudflare edge blocks for 60 s after ~25 fast calls
MIN_FREE_GB = 5.0             # stop writing trades below this much free disk
TRADE_Q_MAX = 15              # busy coins arrive faster than 20 calls/min can fetch -> skip (and count) the extras
PAUSE_FILE = "pause_trades"   # while spike/pause_trades exists, trade capture waits (base_rate.py borrows pump.fun)

_lock = threading.Lock()
_sched = []                   # heap of (due_ts, mint, created_ts, checkpoint_min)
_trade_q = queue.Queue()
_dead = set()
_buf = {}                     # path -> list of lines waiting for the next gzip flush
_stats = {"created": 0, "migrated": 0, "dex_calls": 0, "dex_rows": 0, "dex_err": 0,
          "trade_coins": 0, "trade_skipped_q": 0, "trade_calls": 0, "trade_err": 0, "ws_reconnects": 0}


def log(msg):
    print(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


def day_file(kind, ts, ext="jsonl"):
    d = datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")
    folder = os.path.join(DATA, kind)
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, f"{d}.{ext}")


def append_jsonl(kind, ts, obj):
    line = json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n"
    with _lock:
        _buf.setdefault(day_file(kind, ts, "jsonl.gz"), []).append(line)


def flush():
    with _lock:
        items = [(p, lines) for p, lines in _buf.items() if lines]
        _buf.clear()
        for path, lines in items:              # one gzip member per flush; gzip.open reads them all
            with gzip.open(path, "at", encoding="utf-8") as f:
                f.writelines(lines)


def flush_loop():
    while True:
        time.sleep(FLUSH_S)
        try:
            flush()
        except Exception as e:  # noqa: BLE001
            log(f"flush error {type(e).__name__}: {str(e)[:150]}")


def schedule(mint, created_ts):
    now = time.time()
    with _lock:
        for cp in CHECKPOINTS_MIN:
            due = created_ts + cp * 60
            if due >= now - 120:                      # skip checkpoints missed by more than 2 min
                heapq.heappush(_sched, (due, mint, created_ts, cp))


# ---------------------------------------------------------------- live launch feed (PumpPortal)
KEEP_CREATE = ("mint", "signature", "traderPublicKey", "initialBuy", "solAmount", "marketCapSol",
               "vSolInBondingCurve", "vTokensInBondingCurve", "bondingCurveKey", "name", "symbol", "uri",
               "pool", "is_mayhem_mode")


def ws_loop():
    backoff = 2
    while True:
        try:
            with connect(WS_URL, max_size=2 ** 22, open_timeout=20) as ws:
                ws.send(json.dumps({"method": "subscribeNewToken"}))
                ws.send(json.dumps({"method": "subscribeMigration"}))
                log("ws connected")
                backoff = 2
                while True:
                    raw = ws.recv(timeout=180)       # no launch for 3 minutes = something is wrong
                    d = json.loads(raw)
                    now = time.time()
                    kind = d.get("txType")
                    if kind == "create" and d.get("mint"):
                        row = {k: d.get(k) for k in KEEP_CREATE if k in d}
                        row["ev"] = "create"
                        row["ts"] = round(now, 3)
                        append_jsonl("events", now, row)
                        schedule(d["mint"], now)
                        _stats["created"] += 1
                    elif kind == "migrate" or (d.get("mint") and "pool" in d and kind is None):
                        row = dict(d)
                        row["ev"] = "migrate"
                        row["ts"] = round(now, 3)
                        append_jsonl("events", now, row)
                        _stats["migrated"] += 1
                    elif "message" not in d:
                        row = dict(d)
                        row["ev"] = "other"
                        row["ts"] = round(now, 3)
                        append_jsonl("events", now, row)
        except Exception as e:  # noqa: BLE001 -- keep recording whatever happens
            _stats["ws_reconnects"] += 1
            log(f"ws error {type(e).__name__}: {str(e)[:200]} -- reconnect in {backoff}s")
            time.sleep(backoff)
            backoff = min(backoff * 2, 120)


# ---------------------------------------------------------------- DexScreener snapshots
def compact_pair(p):
    info = p.get("info") or {}
    return {
        "dex": p.get("dexId"), "pair": p.get("pairAddress"), "px": p.get("priceUsd"),
        "pxn": p.get("priceNative"), "mc": p.get("marketCap"), "fdv": p.get("fdv"),
        "liq": (p.get("liquidity") or {}).get("usd"), "tx": p.get("txns"), "vol": p.get("volume"),
        "chg": p.get("priceChange"), "pc": p.get("pairCreatedAt"),
        "web": len(info.get("websites") or []), "soc": [s.get("type") for s in info.get("socials") or []],
        "img": bool(info.get("imageUrl")), "boost": (p.get("boosts") or {}).get("active"),
        "labels": p.get("labels"),
    }


def dex_loop():
    s = requests.Session()
    while True:
        now = time.time()
        batch = []
        with _lock:
            n_due = sum(1 for x in _sched if x[0] <= now) if _sched and _sched[0][0] <= now else 0
            if n_due < 30 and (not _sched or _sched[0][0] > now - BATCH_WAIT_S):
                n_due = 0                             # wait to fill a request (up to 30 coins), max 20 s late
            while n_due and _sched and _sched[0][0] <= now and len(batch) < 30:
                item = heapq.heappop(_sched)
                if item[1] not in _dead:
                    batch.append(item)
        if not batch:
            time.sleep(1)
            continue
        mints = list(dict.fromkeys(b[1] for b in batch))
        try:
            r = s.get(DEX_URL + ",".join(mints), timeout=20)
            _stats["dex_calls"] += 1
            if r.status_code == 429:
                log("dexscreener 429 -- backing off 60s")
                with _lock:
                    for b in batch:
                        heapq.heappush(_sched, b)
                time.sleep(60)
                continue
            pairs = r.json() if r.ok else []
        except Exception as e:  # noqa: BLE001
            _stats["dex_err"] += 1
            log(f"dex error {type(e).__name__}: {str(e)[:150]}")
            pairs = None
        t = time.time()
        by_mint = {}
        for p in pairs or []:
            m = (p.get("baseToken") or {}).get("address")
            if m:
                by_mint.setdefault(m, []).append(compact_pair(p))
        for due, mint, created, cp in batch:
            row = {"mint": mint, "cp": cp, "age": round(t - created, 1), "ts": round(t, 1),
                   "ok": pairs is not None, "pairs": by_mint.get(mint, [])}
            append_jsonl("dex", t, row)
            _stats["dex_rows"] += 1
            if cp == TRADES_AT_MIN and row["ok"]:
                h1 = sum((x.get("tx") or {}).get("h1", {}).get(k, 0) or 0
                         for x in row["pairs"] for k in ("buys", "sells"))
                if h1 >= TRADES_MIN_TXNS_H1:
                    if _trade_q.qsize() < TRADE_Q_MAX:
                        _trade_q.put((mint, created))
                    else:
                        _stats["trade_skipped_q"] += 1
                if h1 < DEAD_TXNS_H1:
                    _dead.add(mint)
        time.sleep(DEX_GAP_S)


# ---------------------------------------------------------------- first-hour trades (pump.fun)
def iso_to_ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def compact_trade(t):
    prog = {"pump": "c", "pump-amm": "a"}.get(t.get("program"), t.get("program"))   # c = curve, a = PumpSwap
    return [int(iso_to_ts(t["timestamp"])), t.get("userAddress"), "b" if t.get("type") == "buy" else "s",
            t.get("amountSol"), t.get("baseAmount"), t.get("priceSol"), prog]


def trades_loop():
    s = requests.Session()
    recent = []                   # call times, to learn pump.fun's real limit from the 429s
    while True:
        mint, created = _trade_q.get()
        while os.path.exists(os.path.join(ROOT, "spike", PAUSE_FILE)):
            time.sleep(5)
        if shutil.disk_usage(DATA).free / 1e9 < MIN_FREE_GB:
            log("disk below 5 GB free -- skipping trade capture")
            continue
        trades, cursor, complete, pages, err = [], "0", False, 0, None
        while pages < TRADES_MAX_PAGES:
            try:
                r = s.get(TRADES_URL.format(mint=mint),
                          params={"limit": 100, "cursor": cursor, "minSolAmount": 0}, timeout=20)
                _stats["trade_calls"] += 1
                now = time.time()
                recent = [x for x in recent if x > now - 60] + [now]
                if r.status_code == 429:
                    wait = int(r.headers.get("Retry-After") or 60) + 2
                    log(f"pump.fun 429 after {len(recent)} calls in the last 60 s -- waiting {wait}s")
                    time.sleep(wait)
                    continue
                pages += 1
                d = r.json()
            except Exception as e:  # noqa: BLE001
                _stats["trade_err"] += 1
                err = f"{type(e).__name__}: {str(e)[:100]}"
                break
            page = d.get("trades") or []
            trades.extend(compact_trade(t) for t in page)
            pg = d.get("pagination") or {}
            if not page or not pg.get("hasMore"):
                complete = True
                break
            if iso_to_ts(page[-1]["timestamp"]) <= created - 5:
                complete = True
                break
            cursor = pg.get("nextCursor")
            time.sleep(PUMP_GAP_S)
        t = time.time()
        row = {"mint": mint, "created": round(created, 1), "fetched": round(t, 1), "pages": pages,
               "complete": complete, "err": err, "trades": trades}
        line = json.dumps(row, separators=(",", ":")) + "\n"
        with _lock:
            with gzip.open(day_file("trades", t, "jsonl.gz"), "at", encoding="utf-8") as f:
                f.write(line)
        _stats["trade_coins"] += 1
        time.sleep(PUMP_GAP_S)


# ---------------------------------------------------------------- restart recovery + status
def rebuild_schedule():
    """After a restart, re-schedule the remaining checkpoints of coins launched in the last 25 h."""
    now, n = time.time(), 0
    for back in (0, 1):
        path = day_file("events", now - back * 86400, "jsonl.gz")
        if not os.path.exists(path):
            continue
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if d.get("ev") == "create" and now - d["ts"] < 25 * 3600:
                    schedule(d["mint"], d["ts"])
                    n += 1
    log(f"rebuilt schedule for {n} recent coins ({len(_sched)} checkpoints pending)")


def status_loop():
    while True:
        time.sleep(600)
        free = shutil.disk_usage(DATA).free / 1e9
        log(f"status {json.dumps(_stats)} pending_cp={len(_sched)} trade_q={_trade_q.qsize()} free_gb={free:.1f}")


if __name__ == "__main__":
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(ROOT, "spike", "recorder.pid"), "w") as f:
        f.write(str(os.getpid()))
    log(f"recorder start pid={os.getpid()} python={sys.version.split()[0]}")
    rebuild_schedule()
    for fn in (ws_loop, dex_loop, trades_loop, status_loop, flush_loop):
        threading.Thread(target=fn, daemon=True, name=fn.__name__).start()
    while True:
        time.sleep(3600)
