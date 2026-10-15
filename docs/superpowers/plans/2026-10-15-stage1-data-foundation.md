# Stage 1 — Data Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the overnight spike with a robust, restart-safe tracker process that records every pump.fun launch, takes DexScreener snapshots, saves busy coins' trades incrementally from their first minutes, and grades every candidate coin at 24 h — all inside pump.fun's real request limit.

**Architecture:** One Python process (`python -m tracker.main`) with threads: a PumpPortal feed, a scheduler that turns due checkpoints (persisted in SQLite) into work, a DexScreener batch worker, and one pump.fun worker that runs a priority queue of trade/grade jobs through a shared token-bucket limiter. Bulky raw data goes to buffered gzip JSONL day files; state lives in `data/v1/tracker.db`.

**Tech Stack:** Python 3.14, stdlib (`sqlite3`, `threading`, `gzip`, `zlib`), `requests`, `websockets` (sync client). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-10-15-solana-runner-tracker-design.md` (sections 5, 6, 8, 12, 13, 14.1).

## Global Constraints

- The tracker **never trades**: no wallet, no keys, no transaction sending, no link to Candle's trading.
- pump.fun (`swap-api.pump.fun`): **<= 20 requests/min** for the whole tracker, one shared limiter; obey `Retry-After` (+2 s).
- DexScreener (`api.dexscreener.com`): **<= 15 requests/min**, batches of <= 30 mints, a batch waits at most 20 s to fill.
- PumpPortal: one websocket, free methods only (`subscribeNewToken`, `subscribeMigration`).
- Plain `python-requests` user agent; never disguise requests; never bypass Cloudflare checks.
- Disk: stop writing trades and candles when free space < **5 GB**; keep events and snapshots.
- Instant-graduation launch = create with `solAmount >= 80` OR migration within **5 s** of creation; flag `instant=1`.
- Decision moments `MOMENTS_MIN = [2, 5, 10, 15, 30, 60]`; runner = peak >= **10x** entry within **24 h** of launch; entry = close of the 1-minute candle containing T+1 min, in SOL.
- No date/hour/weekday values stored as features (not relevant to stage 1 code, but don't add any).
- Tests: plain scripts in `tests/` using `tests/_t.py`; run all with `python tests/run_all.py`; write each test before its code.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; repo identity is already set (sai).
- The spike (`spike/recorder.py`) keeps running until Task 10's switchover; while both run, the spike's trade capture is paused (`spike/pause_trades` file exists).

## Review Focus

1. **PC wakes from sleep with hours of overdue checkpoints** — the tracker must not burst past the limits; overdue trade jobs past their deadline are dropped and counted; a missed 1-minute grading window falls back to a coarse 5-minute grade. (Tests in Tasks 5, 8, 9.)
2. **pump.fun answers with an HTML Cloudflare page, a 429, or garbage** — no crash, counted, retried within limits. (Test in Task 2.)
3. **PumpPortal sends the same coin twice** or reconnects mid-stream — one coin row, checkpoints scheduled once, the outage recorded as a gap. (Tests in Tasks 3, 4.)
4. **Disk drops below 5 GB** — trades/candles stop, events/snapshots continue, status shows a warning. (Test in Task 6.)
5. **Stopped and restarted mid-run** — queued-but-unfinished checkpoints run after restart, nothing scheduled twice, buffered rows flushed on a graceful stop. (Tests in Tasks 3, 9.)

---

## File Structure

```
tracker/__init__.py      empty
tracker/config.py        every constant above + paths (ROOT, DATA_DIR = ROOT/data/v1, DB_PATH)
tracker/limiter.py       TokenBucket
tracker/http.py          Http.get_json (limiter + 429/HTML handling + stats)
tracker/store.py         Store: SQLite state + wallet ids + candle cache + buffered gz day files
tracker/feed.py          parse_event, schedule_coin, Feed thread
tracker/snapshots.py     compact_pair, pick_batch, apply_snapshot, Snapshotter thread
tracker/jobs.py          Job, JobQueue, Worker
tracker/trades.py        gate, fetch_new_trades, save_trades, trade_job
tracker/grader.py        is_candidate, parse_candles, grade, grade1m_job, grade5m_job, audit_mints
tracker/main.py          wiring, scheduler loop, status, heartbeat/gaps, stop file, pid
tracker/importer.py      one-time import of spike data
start_tracker.ps1, stop_tracker.ps1
tests/_t.py, tests/run_all.py, tests/test_<module>.py
```

---

### Task 1: Scaffold, config, test harness, token bucket

**Files:**
- Create: `tracker/__init__.py`, `tracker/config.py`, `tracker/limiter.py`, `tests/_t.py`, `tests/run_all.py`, `tests/test_limiter.py`

**Interfaces:**
- Produces: `config` constants: `ROOT, DATA_DIR, DB_PATH, PUMP_PER_MIN=20, PUMP_BURST=3, DEX_PER_MIN=15, DEX_BURST=2, SNAPSHOT_AGES_MIN=[1,2,3,5,10,15,30,60,120,240,480,1440], TRADE_AGES_MIN=[2,5,10,15,30,60], TRADE_DELAY_S=40, TRADE_GATE_M5_TXNS=10, TRADE_MAX_PAGES=40, TRADE_DEADLINE_S={2:300,5:300,10:300,15:300,30:900,60:900}, DEAD_AT_MIN=60, DEAD_H1_TXNS=5, INSTANT_SOL=80, INSTANT_MIGRATE_S=5, GRADE1M_AGE_H=15, GRADE1M_DEADLINE_H=16.5, GRADE5M_AGE_H=24.5, MOMENTS_MIN=[2,5,10,15,30,60], RUNNER_MULT=10, HORIZON_H=24, BATCH_WAIT_S=20, FLUSH_S=20, MIN_FREE_GB=5, AUDIT_EVERY_DAYS=7, AUDIT_N=200, PRIO={"grade1m":0,"trades":1,"grade5m":2,"audit":3}, WS_URL, DEX_URL="https://api.dexscreener.com/tokens/v1/solana/", PUMP_TRADES="https://swap-api.pump.fun/v2/coins/{mint}/trades", PUMP_CANDLES="https://swap-api.pump.fun/v2/coins/{mint}/candles"`.
- Produces: `TokenBucket(per_min: float, burst: int, clock=time.monotonic, sleep=time.sleep)` with `wait() -> None` and `block_for(seconds: float) -> None`.
- Produces: `tests/_t.py: run(ns: dict) -> None` runs every `test_*` callable in `ns`, prints PASS/FAIL per test, exits 1 on any failure. `tests/run_all.py` runs each `tests/test_*.py` in a subprocess (cwd = repo root, `-I` not used) and exits non-zero if any fails.

- [ ] **Step 1: Write the failing test** `tests/test_limiter.py`

```python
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

if __name__ == "__main__": run(globals())
```

- [ ] **Step 2: Run it to verify it fails** — `python tests/test_limiter.py` → FAIL (ModuleNotFoundError: tracker).
- [ ] **Step 3: Implement** `tracker/__init__.py`, `tracker/config.py`, `tracker/limiter.py` (thread-safe with a `threading.Lock`; tokens refill continuously at `per_min/60` per second up to `burst`; `block_for` sets `blocked_until` and empties the bucket), `tests/_t.py`, `tests/run_all.py`.
- [ ] **Step 4: Run** `python tests/run_all.py` → `test_limiter.py: 2 passed`, exit 0.
- [ ] **Step 5: Commit** — `git add tracker tests && git commit -m "Tracker: config, token bucket, test harness"` (+ Co-Authored-By line).

---

### Task 2: Polite HTTP client

**Files:**
- Create: `tracker/http.py`, `tests/test_http.py`

**Interfaces:**
- Consumes: `TokenBucket` (Task 1).
- Produces: `Http(buckets: dict[str, TokenBucket], session=None, log=print)`; `get_json(url: str, params: dict | None = None, timeout: float = 20) -> tuple[int, object | None]`; `stats: dict[str, dict[str, int]]` keyed by host with counters `calls, s429, errors, bad_json`. Status 0 = network exception. On 429: `block_for(int(Retry-After or 60) + 2)` then retry, at most 2 retries, then `(429, None)`. 200 with a non-JSON body → `(200, None)` and `bad_json += 1`. Hosts without a bucket are not rate-limited.

- [ ] **Step 1: Write the failing tests** `tests/test_http.py` with a `FakeSession` whose `get()` pops scripted responses (`status_code`, `headers`, `text`, `json()` raising `ValueError` for HTML):
  - `test_ok_json`: 200 `{"a":1}` → `(200, {"a":1})`, `stats["x.test"]["calls"] == 1`.
  - `test_429_then_ok`: 429 with `Retry-After: 5`, then 200 → returns `(200, ...)`; bucket's `block_for` received `7`; `s429 == 1`.
  - `test_html_page_is_not_json`: 200 with `<!doctype html>` → `(200, None)`, `bad_json == 1`.
  - `test_three_429s_gives_up`: three 429s → `(429, None)`, exactly 3 session calls.
  - `test_network_error`: session raises `requests.ConnectionError` → `(0, None)`, `errors == 1`.
- [ ] **Step 2: Run** `python tests/test_http.py` → FAIL (no module `tracker.http`).
- [ ] **Step 3: Implement** `Http` in `tracker/http.py` (host via `urllib.parse.urlsplit(url).netloc`; inject a recording fake bucket in tests).
- [ ] **Step 4: Run** `python tests/run_all.py` → all pass.
- [ ] **Step 5: Commit** — "Tracker: polite HTTP client (limiter, Retry-After, HTML guard)".

---

### Task 3: Store (SQLite state, wallet ids, candle cache, day files)

**Files:**
- Create: `tracker/store.py`, `tests/test_store.py`

**Interfaces:**
- Produces: `Store(data_dir: pathlib.Path, clock=time.time, disk_free_gb=None)` (one `sqlite3` connection, `check_same_thread=False`, WAL, every method under one `threading.RLock`). Methods:
  - `add_coin(row: dict) -> bool` (INSERT OR IGNORE; True if new). Columns: `mint PK, created, creator, name, symbol, uri, initial_buy, sol_amount, mc_sol, instant INT DEFAULT 0, migrated REAL, dead INT DEFAULT 0, last_m5 INT, last_h1 INT, last_snap REAL, snap_lo_mc REAL, x2_seen INT DEFAULT 0, last_slot INTEGER, trade_fetches INT DEFAULT 0, trades_saved INT DEFAULT 0, graded INT DEFAULT 0, source TEXT DEFAULT 'live'`.
  - `coin(mint) -> dict | None`; `update_coin(mint, **fields) -> None`.
  - `mark_migrated(mint, ts) -> None` — sets `migrated=ts`; sets `instant=1` if `ts - created <= INSTANT_MIGRATE_S`.
  - `schedule(mint, kind, age_min, due, deadline=None) -> None` (INSERT OR IGNORE into `checkpoints(mint, kind, age_min REAL, due REAL, deadline REAL, state INT DEFAULT 0, PK(mint,kind,age_min))`; index `(kind, state, due)`). States: 0 pending, 1 queued, 2 done, 3 skipped, 4 dropped.
  - `take_due(kind, now, limit) -> list[dict]` — pending rows with `due <= now`, oldest first, marked state 1.
  - `peek_due(kind, now) -> tuple[int, float | None]` — (count of pending due rows, oldest due).
  - `finish(mint, kind, age_min, state) -> None`; `skip_rest(mint, kind, after_age) -> None` (pending rows of that kind with larger age → 3); `requeue_queued() -> int` (state 1 → 0).
  - `wallet_ids(addrs: list[str]) -> list[int]` (table `wallets(id INTEGER PK, addr TEXT UNIQUE)`).
  - `put_candles1m(mint, candles: list) / get_candles1m(mint) -> list | None / drop_candles1m(mint)` — zlib-compressed JSON blob in `candles1m(mint PK, blob)`.
  - `put_grade(mint, moment, g: dict) -> None` into `grades(mint, moment INT, alertable INT, entry REAL, peak REAL, runner INT, mins_to_10x REAL, dip REAL, p24 REAL, coarse INT, graduated INT, instant INT, audit INT DEFAULT 0, PK(mint, moment))`.
  - `add_pair(pair, mint, dex)`; `add_gap(start, end, reason)`; `meta_get(key, default=None)`, `meta_set(key, value)`.
  - `append(kind: str, obj: dict, ts: float | None = None) -> None` — buffers a JSON line for `data_dir/kind/YYYY-MM-DD.jsonl.gz` (UTC day of `ts or clock()`); `flush() -> None` writes each buffer as one gzip member; `close()` flushes and closes the DB.
  - `disk_ok() -> bool` — `disk_free_gb()` (default `shutil.disk_usage(data_dir).free / 1e9`) `>= MIN_FREE_GB`.
  - `prune(before_ts) -> int` — deletes checkpoints with state >= 2 and `due < before_ts`.

- [ ] **Step 1: Write the failing tests** `tests/test_store.py` (each test uses a fresh `tempfile.TemporaryDirectory()`):
  - `test_add_coin_twice_is_one_row`: second `add_coin` with the same mint returns False; `coin()["name"]` unchanged.
  - `test_mark_migrated_instant`: created 100.0, `mark_migrated(m, 103.0)` → `instant == 1`; another coin migrated at +600 s → `instant == 0`.
  - `test_take_due_marks_queued_and_requeue`: schedule 3 rows (due 10, 20, 999); `take_due(kind, 50, 10)` returns 2 (oldest first); a second call returns 0; `requeue_queued() == 2`; then `take_due` returns the 2 again.
  - `test_schedule_is_idempotent`: scheduling the same (mint, kind, age) twice leaves one row.
  - `test_skip_rest`: dex rows at ages 60,120,240 pending; `skip_rest(m, "dex", 60)` → 120 and 240 are state 3, 60 untouched.
  - `test_wallet_ids_stable`: `wallet_ids(["A","B","A"])` → `[x, y, x]`; a later call for `["B"]` returns `[y]`.
  - `test_candles1m_roundtrip`: put/get equal; after drop → None.
  - `test_append_flush_reads_back`: two appends to `"events"` then `flush()`; reading the day file with `gzip.open(..., "rt")` yields both objects in order.
  - `test_disk_guard`: `Store(d, disk_free_gb=lambda: 4.9).disk_ok() is False`; with 5.0 → True.
- [ ] **Step 2: Run** → FAIL (no module).
- [ ] **Step 3: Implement** `tracker/store.py`.
- [ ] **Step 4: Run** `python tests/run_all.py` → all pass.
- [ ] **Step 5: Commit** — "Tracker: SQLite store, wallet ids, candle cache, gzip day files".

---

### Task 4: Feed (PumpPortal launches + graduations)

**Files:**
- Create: `tracker/feed.py`, `tests/test_feed.py`, `tests/fixtures/create.json`, `tests/fixtures/migrate.json` (copy one real create and one real migrate event from `data/events/2026-10-15.jsonl.gz`, minus `ev`/`ts`)

**Interfaces:**
- Consumes: `Store` (Task 3), config.
- Produces: `parse_event(d: dict, now: float) -> tuple[str, dict] | None` — create → `("create", {"mint", "created": now, "creator": traderPublicKey, "name", "symbol", "uri", "initial_buy": initialBuy, "sol_amount": solAmount, "mc_sol": marketCapSol, "instant": 1 if solAmount >= INSTANT_SOL else 0, "signature", "pool"})`; `txType == "migrate"` → `("migrate", {"mint", "ts": now, "pool", "signature"})`; a dict with only `message` → `None`; anything else → `("other", d)`.
- Produces: `schedule_coin(store: Store, coin: dict) -> None` — for each `a` in `SNAPSHOT_AGES_MIN`: `("dex", a, created + 60a)`; each `a` in `TRADE_AGES_MIN`: `("trades", a, created + 60a + TRADE_DELAY_S, deadline = due + TRADE_DEADLINE_S[a])`; `("grade1m", GRADE1M_AGE_H*60, created + GRADE1M_AGE_H*3600, deadline = created + GRADE1M_DEADLINE_H*3600)`; `("grade5m", GRADE5M_AGE_H*60, created + GRADE5M_AGE_H*3600)`.
- Produces: `Feed(store, log=print)` thread — on create: `store.append("events", row)`; if `store.add_coin(row)` → `schedule_coin`; on migrate: append + `mark_migrated`; reconnect backoff 2 → 120 s; a disconnect longer than 10 s → `store.add_gap(start, end, "feed")`; `stats` counters `created, migrated, reconnects`.

- [ ] **Step 1: Write the failing tests** `tests/test_feed.py`:
  - `test_parse_create_fixture`: fields mapped as above; `instant == 0` for the fixture with `solAmount` 0.98.
  - `test_parse_instant_create`: same fixture with `solAmount = 85.005` → `instant == 1`.
  - `test_parse_migrate_and_ack`: migrate fixture → `("migrate", {...})`; `{"message": "Successfully subscribed"}` → `None`.
  - `test_schedule_coin_counts_and_deadlines`: on a temp `Store`, `schedule_coin` for created=1000 → 12 dex + 6 trades + 1 grade1m + 1 grade5m rows; the trades row at age 2 has `due == 1160` and `deadline == 1460`; grade1m `deadline == 1000 + 16.5*3600`.
  - `test_duplicate_create_schedules_once`: feeding the same create twice through the Feed's handler method (`Feed.handle(d, now)`, no network) leaves 20 checkpoint rows, not 40.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `tracker/feed.py` (`Feed.handle` holds the per-message logic so it's testable; `Feed.run` owns the websocket loop like the spike's `ws_loop`, `recv(timeout=180)`).
- [ ] **Step 4: Run** `python tests/run_all.py` → all pass.
- [ ] **Step 5: Commit** — "Tracker: PumpPortal feed, instant flag, checkpoint scheduling".

---

### Task 5: DexScreener snapshots

**Files:**
- Create: `tracker/snapshots.py`, `tests/test_snapshots.py`

**Interfaces:**
- Consumes: `Store`, `Http`.
- Produces: `compact_pair(p: dict) -> dict` (same fields as the spike's: `dex, pair, px, pxn, mc, fdv, liq, tx, vol, chg, pc, web, soc, img, boost, labels`).
- Produces: `pick_batch(n_due: int, oldest_due: float | None, now: float) -> bool` — True if `n_due >= 30` or (`oldest_due` is not None and `now - oldest_due >= BATCH_WAIT_S`).
- Produces: `apply_snapshot(store, mint, age_min, pairs: list[dict], now) -> None` — `last_m5` = sum of m5 buys+sells over pairs, `last_h1` likewise for h1, `last_snap = now`; `mc` = max of `mc or fdv` over pairs; if `snap_lo_mc` set and `mc >= 2 * snap_lo_mc` → `x2_seen = 1`; then `snap_lo_mc = min(snap_lo_mc, mc)`; `add_pair` for each pair; if `age_min == DEAD_AT_MIN` and `last_h1 < DEAD_H1_TXNS` → `dead = 1` and `store.skip_rest(mint, "dex", age_min)`.
- Produces: `Snapshotter(store, http, log=print)` thread — every 1 s: `peek_due("dex", now)`; if `pick_batch` → `take_due(.., 30)`, one GET for the unique mints; status 200 with a list → `store.append("snapshots", {"mint","age","ts","pairs"})`, `apply_snapshot`, `finish(..., 2)`; otherwise put rows back to state 0 if `now - due < 600` else `finish(..., 4)`. Waits for the bucket (DEX limiter) before each call.

- [ ] **Step 1: Write the failing tests**:
  - `test_pick_batch`: `(30, None, 0)` True; `(5, 100.0, 115.0)` False; `(5, 100.0, 120.0)` True; `(0, None, 5)` False.
  - `test_x2_seen_sequence`: snapshots with mc 3000 → 2500 → 5100: after the third, `x2_seen == 1`; with 3000 → 2500 → 4900 it stays 0.
  - `test_dead_at_60_skips_later`: coin scheduled via `schedule_coin`; `apply_snapshot(age 60, h1 = 3 txns)` → `dead == 1`; dex rows at 120..1440 are state 3.
  - `test_overdue_after_sleep_is_batched_not_burst` (Review Focus 1): 2,000 dex rows all overdue by 8 h; drive one `Snapshotter.step(now)` (the loop body, network replaced by a fake `Http` that records calls and returns `[]`) 5 times → exactly 5 calls of <= 30 mints each, and rows overdue > 600 s that fail are state 4, not re-queued forever.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `tracker/snapshots.py` (`Snapshotter.step(now)` = one loop iteration, `run()` calls it then sleeps 1 s).
- [ ] **Step 4: Run** `python tests/run_all.py` → all pass.
- [ ] **Step 5: Commit** — "Tracker: DexScreener snapshots (batched, dead coins, x2 flag)".

---

### Task 6: pump.fun job queue + incremental trade saver

**Files:**
- Create: `tracker/jobs.py`, `tracker/trades.py`, `tests/test_jobs.py`, `tests/test_trades.py`

**Interfaces:**
- Produces (`jobs.py`): `Job` dataclass ordered by `(priority, due, seq)`, other fields `kind: str, fn: Callable[[], None], deadline: float | None, on_drop: Callable[[], None] | None`; `JobQueue(clock=time.time)` with `put(job)`, `get(timeout: float) -> Job | None` (skips jobs whose `deadline < clock()`, calls `on_drop`, counts `dropped[kind]`), `qsize()`; `Worker(queue, log=print)` thread running `job.fn()` and logging exceptions without dying.
- Produces (`trades.py`):
  - `gate(coin: dict) -> bool` = `(coin["last_m5"] or 0) >= TRADE_GATE_M5_TXNS` or (`coin["migrated"]` and not `coin["instant"]`) or (`coin["trade_fetches"] > 0` and `(coin["last_m5"] or 0) > 0`).
  - `fetch_new_trades(http, mint, last_slot: int | None, max_pages=TRADE_MAX_PAGES) -> tuple[list[dict], bool, int]` — pages `PUMP_TRADES` with `limit=100, cursor=<"0" then nextCursor>, minSolAmount=0`, newest first; keeps trades whose `int(slotIndexId) > last_slot` (all if None); stops at the first old trade (complete=True), when `hasMore` is false (complete=True), or after `max_pages` (complete=False); a non-200 / None page stops with complete=False. Returns trades oldest-first.
  - `save_trades(store, mint, age_min, trades, complete, pages, now) -> int` — compact rows `[ts:int, wallet_id:int, "b"|"s", sol:float, tokens:float, price_sol:float, "c"|"a"|<program>, slot:int]` (wallet ids via `store.wallet_ids`, `"pump"→"c"`, `"pump-amm"→"a"`); `store.append("trades", {"mint","age","fetched","pages","complete","new": rows})`; updates `last_slot` (max slot), `trade_fetches += 1`, `trades_saved += len(rows)`; returns `len(rows)`.
  - `trade_job(store, http, mint, age_min) -> None` — coin missing or `gate` false → `finish(...,3)`; `not store.disk_ok()` → `finish(...,4)`; else fetch + save → `finish(...,2)`.

- [ ] **Step 1: Write the failing tests**:
  - `test_jobs_priority_then_due`: put trades(due 5), grade1m(due 9), grade5m(due 1) → get order grade1m, trades, grade5m.
  - `test_jobs_expired_dropped`: a job with `deadline` 100 and clock 101 → `get` returns the next job; `dropped["trades"] == 1`; its `on_drop` ran.
  - `test_gate_cases`: busy (`last_m5` 12) True; quiet (3) False; organic graduated True; instant graduated with `last_m5` 0 False; already fetched + `last_m5` 1 True.
  - `test_fetch_stops_at_last_slot`: fake Http with page 1 slots 10..6 (`hasMore` true) and page 2 slots 5..1; `last_slot=3` → returns slots 4..10 oldest-first, complete True, pages 2.
  - `test_fetch_cap_marks_incomplete`: `max_pages=1`, `hasMore` true → complete False, pages 1.
  - `test_save_trades_updates_coin`: 3 trades by wallets A, B, A → coin `last_slot` = max, `trades_saved == 3`, `trade_fetches == 1`; the appended row's wallet ids repeat for A.
  - `test_trade_job_low_disk` (Review Focus 4): store with `disk_free_gb=lambda: 4.0` → checkpoint state 4 and no Http call; `store.append("events", ...)` still works.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `tracker/jobs.py`, `tracker/trades.py`.
- [ ] **Step 4: Run** `python tests/run_all.py` → all pass.
- [ ] **Step 5: Commit** — "Tracker: pump.fun job queue + incremental trade saver".

---

### Task 7: Grader (24 h grades from candles) + weekly audit

**Files:**
- Create: `tracker/grader.py`, `tests/test_grader.py`

**Interfaces:**
- Consumes: `Store`, `Http`, config.
- Produces:
  - `is_candidate(coin: dict) -> bool` = `coin["migrated"]` or `coin["trades_saved"] > 0` or `coin["x2_seen"]`.
  - `parse_candles(rows: list[dict]) -> list[tuple[float, float, float, float, float]]` — `(timestamp/1000, open, high, low, close)` as floats, sorted by time.
  - `grade(moment_min: int, created: float, c1m: list, c5m: list, horizon_s: float = HORIZON_H * 3600) -> dict | None` — returns `None` if no candle (1m or 5m) starts at or before `t_alert = created + 60*moment_min`. Otherwise `t_buy = t_alert + 60`; entry = close of the last 1m candle with `ts <= t_buy` (`coarse = 0`), or, if `c1m` is empty, close of the last 5m candle with `ts <= t_buy` (`coarse = 1`); peak = max high over 1m candles with `t_buy < ts <= created + horizon_s` and 5m candles with `ts > t_buy`, `ts + 300 > c1m_end` (`c1m_end` = last 1m ts + 60, or `t_buy` when no 1m) and `ts <= created + horizon_s`; `mins_to_10x` = minutes from `t_alert` to the first such candle whose high >= `RUNNER_MULT * entry` (None if never); `dip` = min low between `t_buy` and that candle (or the peak candle) divided by entry; `p24` = close of the last candle with `ts <= created + horizon_s` divided by entry. Returns `{"alertable": 1, "entry", "peak", "runner": int(peak >= RUNNER_MULT*entry), "mins_to_10x", "dip", "p24", "coarse"}`.
  - `grade1m_job(store, http, mint) -> None` — not a candidate → `finish(...,3)`; disk low → 4; fetch `PUMP_CANDLES` with `interval="1m", limit=1000, currency="SOL", createdTs=int((created-120)*1000)`; append raw to `"candles"` (`{"mint","interval":"1m","fetched","candles"}`); `put_candles1m`; `finish(...,2)`.
  - `grade5m_job(store, http, mint) -> None` — re-checks `is_candidate` (a coin can become one late) else `finish(...,3)`; fetch `interval="5m"`; append raw; `c1m = get_candles1m(mint) or []`; `put_grade` for every moment where `grade(...)` is not None, with `graduated` and `instant` from the coin; `update_coin(graded=1)`; `drop_candles1m`; `finish(...,2)`.
  - `audit_mints(store, n, now, rng=random) -> list[str]` — up to n random coins with `created` between `now - 72 h` and `now - GRADE5M_AGE_H h`, not candidates, `graded = 0`; the audit job fetches 5m candles and stores grades with `audit = 1` and `coarse = 1`.

- [ ] **Step 1: Write the failing tests** (synthetic candles; created = 0, prices in SOL):
  - `test_runner_from_2min`: 1m candles at ts 0..600 step 60, close 1.0, highs 1.0, except the candle at ts 1200 with high 12.0 → `grade(2, 0, c1m, [])`: entry 1.0, runner 1, `mins_to_10x == 18.0`, coarse 0.
  - `test_not_alertable`: first candle at ts 400 → `grade(5, ...)` is None (t_alert = 300).
  - `test_peak_only_in_5m_tail`: 1m candles at ts 0, 60, …, 57,540 (960 candles, all 1.0, so `c1m_end` = 57,600); a 5m candle at ts 70,200 with high 11.0 → runner 1.
  - `test_beyond_24h_ignored`: same but the 5m spike at ts 90,000 (> 86,400) → runner 0.
  - `test_coarse_when_no_1m` (Review Focus 1): `c1m = []`, 5m candles from 0 → coarse 1, entry = close of the 5m candle starting <= 180.
  - `test_is_candidate`: graduated / trades_saved>0 / x2_seen each True; none → False.
  - `test_grade5m_job_writes_grades`: fake Http returning 5m rows; store has a coin with `trades_saved=1` and a cached 1m list → 6 grade rows (one per moment that is alertable), coin `graded == 1`, candle cache dropped.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `tracker/grader.py`.
- [ ] **Step 4: Run** `python tests/run_all.py` → all pass.
- [ ] **Step 5: Commit** — "Tracker: 24 h grader (1m + 5m candles), coarse fallback, audit picker".

---

### Task 8: Tracker process (wiring, scheduler, status, graceful stop) + start/stop scripts

**Files:**
- Create: `tracker/main.py`, `start_tracker.ps1`, `stop_tracker.ps1`, `tests/test_main.py`

**Interfaces:**
- Consumes: everything above.
- Produces: `Tracker(data_dir=DATA_DIR, clock=time.time, http=None, start_threads=True)` with:
  - `schedule_pump(now) -> int` — moves due `grade1m`, `trades`, `grade5m` checkpoints (`take_due(kind, now, 200)`) into the `JobQueue` as `Job(PRIO[kind], due, seq, kind, fn, deadline, on_drop)`; `on_drop` finishes the checkpoint with state 4; returns jobs added. Audit: if `now - meta "last_audit" >= AUDIT_EVERY_DAYS` days → `audit_mints(...)` jobs at `PRIO["audit"]`, set `last_audit`.
  - `on_start(now)` — `requeue_queued()`; if `now - meta "heartbeat" > 120` → `add_gap(heartbeat, now, "down")`.
  - `check_stop() -> bool` — if `data/v1/STOP` exists: `store.flush()`, `store.close()`, delete the file, return True.
  - `status_line() -> str` — one line with feed/snapshot/http/job counters, queue size, dropped per kind, disk free, and `"LOW DISK"` when `not store.disk_ok()`.
  - `run_forever()` — threads: `Feed`, `Snapshotter`, `Worker`(pump queue), scheduler (`schedule_pump` every 2 s), flusher (`store.flush` every `FLUSH_S`), heartbeat (`meta_set("heartbeat")` every 60 s), status (log every 10 min; `prune(now - 2 days)` once a day); writes `data/v1/tracker.pid`; calls `check_stop()` every 2 s and exits 0 when it returns True.
  - Entry point: `python -m tracker.main`.
- `start_tracker.ps1`: if the pid in `data/v1/tracker.pid` is alive → print "already running" and exit; else rename `data/v1/tracker.out` to `tracker.<yyyyMMdd_HHmmss>.out`, `Start-Process python -ArgumentList '-u','-m','tracker.main' -WorkingDirectory <repo> -WindowStyle Hidden -RedirectStandardOutput data\v1\tracker.out -RedirectStandardError data\v1\tracker.err`, wait 8 s, print the log head.
- `stop_tracker.ps1`: create `data\v1\STOP`; wait up to 30 s for the pid to exit; if still alive → `Stop-Process -Force` and say so.

- [ ] **Step 1: Write the failing tests** `tests/test_main.py` (`Tracker(..., start_threads=False)`, fake clock, fake Http):
  - `test_restart_requeues_and_records_gap` (Review Focus 5): checkpoints in state 1 and a heartbeat 600 s ago → after `on_start(now)` they are state 0 and one gap `(hb, now, "down")` exists.
  - `test_sleep_backlog_drops_expired_trade_jobs` (Review Focus 1): 100 coins whose trade checkpoints are 8 h overdue → `schedule_pump(now)` then draining the queue runs 0 trade jobs; all are state 4; their grade1m jobs (deadline not yet passed for coins < 16.5 h old) run.
  - `test_stop_file_flushes` (Review Focus 5): append one event, create `STOP`, call `check_stop()` → returns True and the day file contains the event.
  - `test_status_line_low_disk`: disk 4 GB → `"LOW DISK" in status_line()`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `tracker/main.py` and both `.ps1` scripts.
- [ ] **Step 4: Run** `python tests/run_all.py` → all pass.
- [ ] **Step 5: Live smoke test** — create `spike/pause_trades` (so the spike stops using pump.fun), run `powershell -File start_tracker.ps1`, wait ~5 min, then check: `tracker.out` shows `ws connected` and no tracebacks; `sqlite3`/Python query shows `coins` > 50, some `checkpoints` with kind `dex` in state 2, at least one `trades` checkpoint in state 2 or 3; `data/v1/events/` and `data/v1/snapshots/` day files exist. Then `powershell -File stop_tracker.ps1` → exits within 30 s, log ends cleanly; start it again (it stays running for Task 10).
- [ ] **Step 6: Commit** — "Tracker: main process, scheduler, status, graceful stop, start/stop scripts".

---

### Task 9: Importer for the spike's data

**Files:**
- Create: `tracker/importer.py`, `tests/test_importer.py`, `tests/fixtures/spike/` (tiny `events/`, `dex/`, `trades/` gz files: 3 coins — one instant, one busy with 2 trades, one quiet)

**Interfaces:**
- Consumes: `Store`, `schedule_coin` (only its grade rows), `apply_snapshot`. Spike dex rows are already in `compact_pair` form, so they are re-used as they are.
- Produces: `import_spike(store, spike_data_dir: pathlib.Path, now: float) -> dict` — reads spike `events/*.jsonl.gz` (create rows → `add_coin(source="spike")`, instant by the same rule; migrate rows → `mark_migrated`), `dex/*.jsonl.gz` (in time order → `apply_snapshot` and `append("snapshots", ...)`), `trades/*.jsonl.gz` (spike rows `[ts, wallet, side, sol, tokens, price, prog(, tx)]` → v1 rows with wallet ids and `slot = None`, `trades_saved` updated); schedules only the **grade** checkpoints still in the future (`grade1m` only if `now < created + GRADE1M_DEADLINE_H h`); returns counts `{coins, migrations, snapshots, trade_rows}`. Running it twice adds nothing new (all inserts idempotent; snapshot/trade appends skipped for coins already `source="spike"` and imported — track with meta key `imported_spike_files`).
- CLI: `python -m tracker.importer <spike_data_dir>` (run only while the tracker is stopped).

- [ ] **Step 1: Write the failing tests**: `test_import_counts` (fixture → 3 coins, 1 instant, busy coin `trades_saved == 2`, quiet coin has grade checkpoints only); `test_import_twice_is_noop` (second run returns zeros and row counts unchanged).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `tracker/importer.py`.
- [ ] **Step 4: Run** `python tests/run_all.py` → all pass.
- [ ] **Step 5: Commit** — "Tracker: importer for the overnight spike data".

---

### Task 10: Side-by-side check, switchover, docs

**Files:**
- Modify: `PROGRESS.md`, `C:\Users\sai\Claude Workspace\WATCHDOG.md` (add the tracker to the health list: alive pid, status line < 15 min old, no LOW DISK; restart with `start_tracker.ps1`), `C:\Users\sai\Claude Workspace\AFTER-RESTART.md` (add `start_tracker.ps1`)
- Create: `tests/compare_with_spike.py`

- [ ] **Step 1: Run side by side for 24 h** (tracker started in Task 8; spike still running with `spike/pause_trades` present). Keep the hourly health check.
- [ ] **Step 2: Compare** — `python tests/compare_with_spike.py <from_ts> <to_ts>` prints creates and migrations counted by each over the same window; **pass = counts within 1%** (gaps listed by either side are excluded). Also print tracker job stats: dropped per kind, trade coins saved per hour, pump.fun calls/min (must average <= 20), 429 count.
- [ ] **Step 3: Switch over** — stop the spike (`Stop-Process` its pid), run `stop_tracker.ps1`, run `python -m tracker.importer data`, run `start_tracker.ps1`; confirm the log is clean and `coins` grew by the imported count.
- [ ] **Step 4: Update docs** — PROGRESS.md (stage 1 done, how to start/stop, where data lives, results of the comparison), WATCHDOG.md and AFTER-RESTART.md lines; replace the session's hourly check prompt to point at `data/v1/tracker.pid` / `tracker.out`.
- [ ] **Step 5: Commit** — "Stage 1 done: tracker replaces the spike" (the two Workspace docs are outside this repo; save them, no commit there).

---

## Self-review notes (done while writing)
- Spec §5 modules `context.py`, `features.py`, `scanner.py`, `api.py`, `lab/`, `extension/`, Candle card belong to stages 2-4 (spec §14) — not in this plan by design.
- Spec §6 wallet ids: kept — measured 15 Oct: ~9 trades per wallet in 8 h; trade files were ~130 MB/day without ids.
- Spec §8 candle paging: verified 15 Oct — the API returns only the latest `limit` candles; no paging parameter works; 5-minute candles reach back to launch. Hence 1m at 15 h (deadline 16.5 h) + 5m at 24.5 h.
- Spec §12 health/after-restart: Task 10 Step 4. Spec §13 tests: every task; the 1% side-by-side check: Task 10.
