"""candle-collect: a log-only collector of NEW coins from free sources (owner, 26 Oct: "Build the free coin collector and
deploy them"; plan: research/data_sources/PLAN.md). It never posts, trades or feeds the tracker; it only writes files.

Sources (no keys, no sign-ups):
  pumpdev    wss://pumpdev.io/ws subscribeNewToken -- every pump.fun create and create_pool, live
  pumpfun    pump.fun's newest-coins list, once a minute (a second page, 5 s later, when the first is all new)
  jupiter    Jupiter lite-api tokens/v2/recent, once a minute (lite-api wants >= 3 s between calls; the Discord bot's
             older-coin shadow uses it from the same server every 10 minutes)
  launchlab  Raydium LaunchLab get/list?sort=new, every 15 minutes (LetsBonk and other LaunchLab sites)

Files: data/collect/<source>/<UTC day>.jsonl while the day runs (one JSON object per line, flushed after every write, so
a crash can only cut the last line -- the next start finishes it with a newline), gzipped to <day>.jsonl.gz at the next
day (written to a temp file, synced, read back and line-counted, then the plain file is replaced by it; a .gz that
doesn't read back cleanly is set aside as <day>.jsonl.gz.corrupt-<time>, never overwritten). Only coins new to that
source are written (memory of the last 3 days, rebuilt from the files at start). Every line has "rx": the receive time
(UTC epoch seconds). One collector per data folder (a lock file).
Stop without a restart: data/collect/OFF (everything) or data/collect/OFF_<source> (one source), checked every loop.
Status: data/collect/status.json and one log line every 10 minutes. Disk guard: nothing is written below 5 GB free.

    python -m collector [--data DIR] [--minutes N]      (N: stop after N minutes -- the smoke test)"""
import argparse
import asyncio
import gzip
import json
import os
import random
import re
import shutil
import signal
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiohttp

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "collect"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36"
PUMPDEV_WS = "wss://pumpdev.io/ws"
PUMPFUN_URL = ("https://frontend-api-v3.pump.fun/coins?offset={offset}&limit=50&sort=created_timestamp&order=DESC"
               "&includeNsfw=true")
JUPITER_URL = "https://lite-api.jup.ag/tokens/v2/recent"
LAUNCHLAB_URL = "https://launch-mint-v1.raydium.io/get/list?sort=new&size=100"
EVERY = {"pumpfun": 60, "jupiter": 60, "launchlab": 900}
SOURCES = ("pumpdev", "pumpfun", "jupiter", "launchlab")
PUMPFUN_PAGE_GAP_S = 5            # pump.fun: at most one call per 5 s
KEEP_DAYS = 3                     # dedupe memory: today and the 2 days before
STATUS_S = 600
MIN_FREE = 5e9                    # disk guard
BODY_MAX, CALL_S = 5_000_000, 30  # an HTTP answer: at most 5 MB, 30 s in all
WS_MSG_MAX = 1_000_000
WS_STALE_S = 180                  # no message for 3 minutes: reconnect
WS_BACKOFF_MIN, WS_BACKOFF_MAX, WS_STABLE_S = 5, 300, 120
POLL_BACKOFF_MAX = 1800
MINT_RE = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}")


def log(text):
    try:
        print(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S} {text}", flush=True)
    except Exception:                                   # noqa: BLE001 -- stdout gone at shutdown
        pass


def utc_day(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")


def _s(x, cap=200):
    """A text field, at most `cap` characters (None stays None)."""
    return None if x is None else str(x)[:cap]


def _n(x):
    try:
        x = float(x)
    except (TypeError, ValueError, OverflowError):     # review: a 400-digit integer overflows float()
        return None
    return x if x == x and abs(x) != float("inf") else None


def _b(x):
    return x if isinstance(x, bool) else None


def _d(x):
    return x if isinstance(x, dict) else {}


def _mint(x):
    return x if isinstance(x, str) and MINT_RE.fullmatch(x) else None


def _secs(ms):
    v = _n(ms)
    return None if v is None else round(v / 1000, 3) if v > 1e11 else v


# ------------------------------------------------------------------ parsers: one source answer -> [(key, record)]
def parse_pumpdev(text):
    """One websocket message -> [] or [(key, record)] for a create / create_pool."""
    try:
        m = json.loads(text)
    except (ValueError, TypeError, RecursionError):
        return []
    if not isinstance(m, dict):
        return []
    d = m["data"] if isinstance(m.get("data"), dict) else m
    kind, mint = d.get("txType"), _mint(d.get("mint"))
    if not mint or kind not in ("create", "create_pool"):
        return []
    if kind == "create":
        rec = {"kind": "create", "mint": mint, "sig": _s(d.get("signature"), 100), "creator": _s(d.get("traderPublicKey"), 50),
               "name": _s(d.get("name"), 80), "symbol": _s(d.get("symbol"), 30), "uri": _s(d.get("uri")),
               "initial_buy": _n(d.get("initialBuy")), "quote_mint": _s(d.get("quoteMint"), 50),
               "quote_amount": _n(d.get("quoteAmount")), "mc_quote": _n(d.get("marketCapQuote")),
               "token_program": _s(d.get("tokenProgram"), 50), "mayhem": d.get("isMayhemMode") is True,
               "cashback": d.get("isCashbackEnabled") is True}
        return [("c:" + mint, rec)]
    rec = {"kind": "pool", "mint": mint, "sig": _s(d.get("signature"), 100), "pool": _s(d.get("pool"), 50),
           "creator": _s(d.get("creator"), 50), "quote_mint": _s(d.get("pairQuoteMint"), 50), "dex": _s(d.get("source"), 30)}
    return [("p:" + mint, rec)]


def _items(body, *path):
    for k in path:
        body = _d(body).get(k)
    return body if isinstance(body, list) else []


def parse_pumpfun(body):
    out = []
    for x in body if isinstance(body, list) else []:
        x = _d(x)
        mint = _mint(x.get("mint"))
        if mint:
            out.append((mint, {"mint": mint, "created": _secs(x.get("created_timestamp")), "creator": _s(x.get("creator"), 50),
                               "name": _s(x.get("name"), 80), "symbol": _s(x.get("symbol"), 30),
                               "twitter": _s(x.get("twitter")), "telegram": _s(x.get("telegram")),
                               "website": _s(x.get("website")), "mc_usd": _n(x.get("usd_market_cap")),
                               "complete": x.get("complete") is True, "program": _s(x.get("program"), 30),
                               "quote_mint": _s(x.get("quote_mint"), 50), "token_program": _s(x.get("token_program"), 50),
                               "pool": _s(x.get("pool_address"), 50)}))
    return out


def parse_jupiter(body):
    out = []
    for x in body if isinstance(body, list) else []:
        x = _d(x)
        mint = _mint(x.get("id"))
        if mint:
            a, fp = _d(x.get("audit")), _d(x.get("firstPool"))
            out.append((mint, {"mint": mint, "name": _s(x.get("name"), 80), "symbol": _s(x.get("symbol"), 30),
                               "launchpad": _s(x.get("launchpad"), 40), "created": _s(x.get("createdAt"), 40),
                               "first_pool": _s(fp.get("id"), 50), "pool_created": _s(fp.get("createdAt"), 40),
                               "dev": _s(x.get("dev"), 50), "holders": _n(x.get("holderCount")),
                               "organic": _n(x.get("organicScore")), "mcap": _n(x.get("mcap")), "price": _n(x.get("usdPrice")),
                               "mint_off": _b(a.get("mintAuthorityDisabled")), "freeze_off": _b(a.get("freezeAuthorityDisabled")),
                               "top_holders_pct": _n(a.get("topHoldersPercentage")), "token_program": _s(x.get("tokenProgram"), 50),
                               "tags": [_s(t, 40) for t in x.get("tags", [])[:10]] if isinstance(x.get("tags"), list) else None}))
    return out


def parse_launchlab(body):
    out = []
    for x in _items(body, "data", "rows"):
        x = _d(x)
        mint = _mint(x.get("mint"))
        if mint:
            out.append((mint, {"mint": mint, "pool": _s(x.get("poolId"), 50), "creator": _s(x.get("creator"), 50),
                               "created": _secs(x.get("createAt")), "name": _s(x.get("name"), 80),
                               "symbol": _s(x.get("symbol"), 30), "website": _s(x.get("website")),
                               "platform": _s(_d(x.get("platformInfo")).get("pubKey"), 50),
                               "platform_name": _s(_d(x.get("platformInfo")).get("name"), 60),
                               "config": _s(_d(x.get("configInfo")).get("name"), 40),
                               "quote_mint": _s(_d(x.get("mintB")).get("address"), 50), "mc": _n(x.get("marketCap")),
                               "finishing": _n(x.get("finishingRate")), "migrate": _s(x.get("migrateType"), 20),
                               "token_program": _s(x.get("mintProgramA"), 50)}))
    return out


PARSERS = {"pumpfun": parse_pumpfun, "jupiter": parse_jupiter, "launchlab": parse_launchlab}


# ------------------------------------------------------------------ storage
class Store:
    """One source's day files and its dedupe memory."""

    def __init__(self, root, source, clock=time.time, free=lambda p: shutil.disk_usage(p).free):
        self.dir = Path(root) / source
        self.dir.mkdir(parents=True, exist_ok=True)
        self.clock, self.free = clock, free
        self.seen = {}                                  # key -> day it was first written
        self.day, self.fh = None, None
        self.written = self.dropped = 0
        self._last_disk_note = 0
        self._compress_all_but(utc_day(self.clock()))
        self._load()

    def _key_of(self, rec):
        kind = rec.get("kind")
        return ("c:" if kind == "create" else "p:" if kind == "pool" else "") + str(rec.get("mint", ""))

    def _days(self):
        today = datetime.fromtimestamp(self.clock(), timezone.utc).date()
        return [(today - timedelta(days=i)).isoformat() for i in range(KEEP_DAYS)]

    def _load(self):
        for day in self._days():
            for p in (self.dir / f"{day}.jsonl", self.dir / f"{day}.jsonl.gz"):
                for rec in _read(p):                    # never raises (review: a corrupt .gz crashed the start)
                    k = self._key_of(rec)
                    if k and k not in self.seen:
                        self.seen[k] = day

    def _compress_all_but(self, day):
        for old in sorted(self.dir.glob("*.jsonl")):
            if old.stem != day:
                try:
                    compress_day(old)
                except Exception as e:                  # noqa: BLE001 -- log it, keep the plain file, keep writing
                    log(f"collect: could not gzip {self.dir.name}/{old.name} ({type(e).__name__}: {str(e)[:100]})")

    def _open(self, day):
        if self.fh:
            try:
                self.fh.close()
            except OSError:
                pass
            self.fh = None
        if self.day != day:                             # a new UTC day (or the first write of this run)
            self._compress_all_but(day)
            keep = set(self._days())
            self.seen = {k: d for k, d in self.seen.items() if d in keep}   # bounded memory
        p = self.dir / f"{day}.jsonl"
        if p.exists() and p.stat().st_size:
            with open(p, "rb") as f:                    # a crash cut the last line: finish it, it stays unreadable alone
                f.seek(-1, 2)
                cut = f.read(1) != b"\n"
            if cut:
                with open(p, "ab") as f:
                    f.write(b"\n")
        self.fh = open(p, "a", encoding="utf-8")
        self.day = day

    def add(self, key, rec):
        """-> True when written (new to this source and room on the disk)."""
        if key in self.seen:
            return False
        now = self.clock()
        if self.free(self.dir) < MIN_FREE:
            self.dropped += 1
            if now - self._last_disk_note > 600:
                self._last_disk_note = now
                log(f"collect: disk below {MIN_FREE / 1e9:.0f} GB free -- {self.dir.name} not written ({self.dropped} dropped)")
            return False
        line = json.dumps({"rx": round(now, 3), **rec}, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
        day = utc_day(now)
        if day != self.day or self.fh is None:
            self._open(day)
        self.seen[key] = day                            # before the write: a failed write is never retried as a dupe
        self.fh.write(line + "\n")
        self.fh.flush()
        self.written += 1
        return True

    def close(self):
        if self.fh:
            try:
                self.fh.flush()
                os.fsync(self.fh.fileno())
                self.fh.close()
            except OSError:
                pass
            self.fh = None


def _read(p):
    """Records of a day file (plain or gzip), skipping broken lines and stopping at a damaged gzip stream. Never raises."""
    out = []
    try:
        if not p.exists():
            return out
        f = gzip.open(p, "rt", encoding="utf-8", errors="replace") if p.suffix == ".gz" else \
            open(p, encoding="utf-8", errors="replace")
        with f:
            for line in f:
                try:
                    r = json.loads(line)
                    if isinstance(r, dict):
                        out.append(r)
                except (ValueError, RecursionError):
                    continue
    except Exception:                                   # noqa: BLE001 -- zlib.error, EOFError, OSError: what's read stays
        pass
    return out


def _fsync_path(p, directory=False):
    try:
        fd = os.open(p, os.O_RDONLY | (getattr(os, "O_DIRECTORY", 0) if directory else 0))
    except OSError:
        return                                          # (Windows can't open a directory: nothing to sync there)
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def compress_day(plain):
    """<day>.jsonl -> <day>.jsonl.gz. The plain file is removed only once the synced .gz reads back with every line.
    An existing .gz is merged in when it reads cleanly; one that doesn't is moved aside (.corrupt-<time>), never lost."""
    plain = Path(plain)
    if not plain.exists():
        return
    gz, tmp = plain.with_suffix(".jsonl.gz"), plain.with_suffix(".jsonl.gz.tmp")
    lines = [x for x in plain.read_bytes().splitlines() if x.strip()]
    if gz.exists():                                     # a crash after an earlier rename, or the clock went back
        try:
            old = gzip.decompress(gz.read_bytes()).splitlines()
        except Exception:                               # noqa: BLE001 -- damaged: keep it aside, untouched
            aside = gz.with_name(f"{gz.name}.corrupt-{int(time.time())}")
            os.replace(gz, aside)
            log(f"collect: {gz.name} did not read back -- kept as {aside.name}")
            old = []
        have = set(old)
        lines = old + [x for x in lines if x not in have]
    with open(tmp, "wb") as raw:
        with gzip.GzipFile(fileobj=raw, mode="wb") as f:
            f.write(b"\n".join(lines) + (b"\n" if lines else b""))
        raw.flush()
        os.fsync(raw.fileno())
    if gzip.decompress(tmp.read_bytes()).splitlines() != lines:
        log(f"collect: compressing {plain.name} did not verify -- plain file kept")
        return
    os.replace(tmp, gz)
    _fsync_path(gz.parent, directory=True)              # the rename is on disk before the plain copy goes
    plain.unlink()                                      # the same lines now live, verified, in the .gz


# ------------------------------------------------------------------ the collector
def backoff(n, base, cap, rnd=random.random):
    """Delay after n failures in a row: base * 2^(n-1) with +-50% jitter, never above cap."""
    return min(cap, base * 2 ** min(max(0, n - 1), 30) * (0.5 + rnd()))


class Collector:
    def __init__(self, data=DATA, clock=time.time, free=None, fetch=None, ws_connect=None, sleep=asyncio.sleep):
        self.data = Path(data)
        self.data.mkdir(parents=True, exist_ok=True)
        kw = {"clock": clock} if free is None else {"clock": clock, "free": free}
        self.stores = {s: Store(self.data, s, **kw) for s in SOURCES}
        self.clock, self.sleep = clock, sleep
        self.fetch, self.ws_connect = fetch, ws_connect
        self.stats = {s: {"new": 0, "calls": 0, "errors": 0, "skipped_rows": 0, "last_ok": None, "reconnects": 0,
                          "last_error": None} for s in SOURCES}
        self.fails = {s: 0 for s in SOURCES}
        self.stop = asyncio.Event()

    def off(self, source=None):
        try:
            return (self.data / "OFF").exists() or (source is not None and (self.data / f"OFF_{source}").exists())
        except OSError:
            return False

    def _error(self, source, what):
        st = self.stats[source]
        st["errors"] += 1
        st["last_error"] = f"{datetime.now(timezone.utc):%H:%M:%S} {what}"[:200]

    def _ok(self, source):
        self.stats[source]["last_ok"] = round(self.clock())
        self.fails[source] = 0

    def take(self, source, rows):
        n = 0
        for key, rec in rows:
            try:
                if self.stores[source].add(key, rec):
                    n += 1
            except Exception as e:                      # noqa: BLE001 -- one odd row is skipped, not the page
                self.stats[source]["skipped_rows"] += 1
                self._error(source, f"row skipped ({type(e).__name__})")
        self.stats[source]["new"] += n
        return n

    async def poll_once(self, source):
        """One poll of a list source -> new rows written (None on failure)."""
        urls = [PUMPFUN_URL.format(offset=0)] if source == "pumpfun" else \
            [JUPITER_URL] if source == "jupiter" else [LAUNCHLAB_URL]
        total = 0
        for i, url in enumerate(urls):
            self.stats[source]["calls"] += 1
            try:
                status, body = await self.fetch(url)
            except asyncio.CancelledError:
                raise
            except Exception as e:                      # noqa: BLE001
                status, body = f"{type(e).__name__}", None
            if status != 200 or body is None:
                self._error(source, f"answer {status}")
                self.fails[source] += 1
                return None
            rows = PARSERS[source](body)
            new = self.take(source, rows)
            total += new
            self._ok(source)
            if source == "pumpfun" and i == 0 and rows and new == len(rows):
                await self.sleep(PUMPFUN_PAGE_GAP_S)   # the whole page was new: take the next one too
                urls.append(PUMPFUN_URL.format(offset=50))
        return total

    async def poll_loop(self, source):
        while not self.stop.is_set():
            try:
                if not self.off(source):
                    await self.poll_once(source)
            except asyncio.CancelledError:
                raise
            except Exception as e:                      # noqa: BLE001 -- never let one source stop the others
                self._error(source, f"{type(e).__name__}: {str(e)[:100]}")
                self.fails[source] += 1
            n = self.fails[source]
            wait = EVERY[source] if n == 0 else max(EVERY[source], backoff(n, EVERY[source], POLL_BACKOFF_MAX))
            await self._wait(wait)

    async def _wait(self, s):
        try:
            await asyncio.wait_for(self.stop.wait(), timeout=s)
        except asyncio.TimeoutError:
            pass

    async def ws_loop(self, source="pumpdev"):
        n = 0
        while not self.stop.is_set():
            started, got = self.clock(), 0
            try:
                if self.off(source):
                    await self._wait(10)
                    continue
                async with self.ws_connect(PUMPDEV_WS) as ws:
                    await ws.send_str(json.dumps({"method": "subscribeNewToken"}))
                    last = self.clock()
                    while not self.stop.is_set() and not self.off(source):
                        try:
                            msg = await asyncio.wait_for(ws.receive(), 10)
                        except asyncio.TimeoutError:
                            if self.clock() - last > WS_STALE_S:
                                self._error(source, "no message for 3 minutes")
                                break
                            continue
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            last = self.clock()
                            got += 1
                            self.take(source, parse_pumpdev(msg.data))
                            self.stats[source]["last_ok"] = round(last)
                        elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSING,
                                          aiohttp.WSMsgType.ERROR):
                            self._error(source, f"socket {msg.type.name}")
                            break
            except asyncio.CancelledError:
                raise
            except Exception as e:                      # noqa: BLE001
                self._error(source, f"{type(e).__name__}: {str(e)[:100]}")
            if self.stop.is_set():
                break
            if self.off(source):
                continue
            self.stats[source]["reconnects"] += 1
            n = 0 if (self.clock() - started >= WS_STABLE_S and got) else n + 1
            await self._wait(backoff(max(n, 1), WS_BACKOFF_MIN, WS_BACKOFF_MAX))

    def status(self):
        try:
            free = round(shutil.disk_usage(self.data).free / 1e9, 1)
        except OSError:
            free = None
        st = {"t": round(self.clock()), "utc": f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}",
              "off": self.off(), "disk_free_gb": free, "sources": {}}
        for s in SOURCES:
            st["sources"][s] = {**self.stats[s], "written_total": self.stores[s].written,
                                "dropped_disk": self.stores[s].dropped, "off": self.off(s), "remembered": len(self.stores[s].seen)}
        tmp = self.data / "status.json.tmp"
        tmp.write_text(json.dumps(st, indent=1), encoding="utf-8")
        os.replace(tmp, self.data / "status.json")
        log("collect status " + " ".join(f"{s}=+{st['sources'][s]['new']}/err{st['sources'][s]['errors']}"
                                          f"/rc{st['sources'][s]['reconnects']}" for s in SOURCES)
            + f" disk={free}GB{' OFF' if st['off'] else ''}")
        return st

    async def status_loop(self):
        while not self.stop.is_set():
            await self._wait(STATUS_S)
            try:
                self.status()
            except Exception as e:                      # noqa: BLE001
                log(f"collect: status failed ({type(e).__name__})")

    def close(self):
        for s in self.stores.values():
            s.close()


async def _http_fetch(session, url):
    """GET -> (status, parsed JSON). The whole body is read (review: read(n) returned only what was buffered), at most
    BODY_MAX bytes and CALL_S seconds."""
    async with session.get(url, timeout=aiohttp.ClientTimeout(total=CALL_S)) as r:
        if r.status != 200:
            return r.status, None
        if (r.content_length or 0) > BODY_MAX:
            return "too big", None
        buf = bytearray()
        async for chunk in r.content.iter_chunked(65536):
            buf += chunk
            if len(buf) > BODY_MAX:
                return "too big", None
        try:
            return 200, json.loads(bytes(buf))
        except (ValueError, RecursionError):
            return "bad json", None


def _lock(data):
    """One collector per data folder -> the open lock file (kept for the process's life), or None if another holds it."""
    f = open(Path(data) / ".lock", "a+")
    try:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except ImportError:                                 # Windows (the smoke test): no flock
        pass
    except OSError:
        f.close()
        return None
    return f


async def run(data=DATA, minutes=None):
    Path(data).mkdir(parents=True, exist_ok=True)
    lock = _lock(data)
    if lock is None:
        log(f"collect: another collector already writes to {data} -- not starting")
        return 2
    col = Collector(data)
    loop = asyncio.get_running_loop()
    for sig in (getattr(signal, "SIGTERM", None), getattr(signal, "SIGINT", None)):
        if sig is not None:
            try:
                loop.add_signal_handler(sig, col.stop.set)
            except (NotImplementedError, RuntimeError):     # Windows: Ctrl+C still ends it
                pass
    try:
        async with aiohttp.ClientSession(headers={"User-Agent": UA, "Accept": "application/json"}) as session:
            col.fetch = lambda url: _http_fetch(session, url)
            col.ws_connect = lambda url: session.ws_connect(url, heartbeat=30, max_msg_size=WS_MSG_MAX,
                                                            timeout=aiohttp.ClientWSTimeout(ws_close=10))
            log(f"collect: started ({', '.join(SOURCES)}) -> {col.data}")
            tasks = [asyncio.create_task(col.ws_loop()), asyncio.create_task(col.status_loop())]
            for i, s in enumerate(("pumpfun", "jupiter", "launchlab")):
                async def staggered(s=s, i=i):
                    await col._wait(7 * i)              # spread the first calls out
                    await col.poll_loop(s)
                tasks.append(asyncio.create_task(staggered()))
            if minutes:
                loop.call_later(minutes * 60, col.stop.set)
            await col.stop.wait()
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
    finally:
        try:
            col.status()
        except Exception as e:                          # noqa: BLE001
            log(f"collect: last status failed ({type(e).__name__})")
        col.close()
        log("collect: stopped")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=str(DATA))
    ap.add_argument("--minutes", type=float, default=None)
    a = ap.parse_args()
    raise SystemExit(asyncio.run(run(Path(a.data), a.minutes)))


if __name__ == "__main__":
    main()
