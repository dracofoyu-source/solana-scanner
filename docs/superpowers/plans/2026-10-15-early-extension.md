# Early Info-Only Extension Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A read-only local API inside the tracker plus a Chrome/Edge extension that shows, on pump.fun and GMGN coin pages, what the tracker knows about that coin, and the tracker's status in a toolbar pop-up.

**Architecture:** `tracker/api.py` runs a stdlib `ThreadingHTTPServer` on 127.0.0.1:8790 in its own thread inside the tracker process, opening `tracker.db` read-only per request. The MV3 extension's background service worker fetches from it (host permission, so no CORS needed) and answers its content script, which reads the coin address from the page URL and draws a small box with `textContent`. Pure logic (address parsing, box text) lives in two small JS files tested with `node --test`.

**Tech Stack:** Python 3.14 stdlib (`http.server`, `sqlite3`, `threading`); Chrome/Edge Manifest V3 (plain JS, no libraries); Node 24 for JS tests.

**Spec:** `docs/superpowers/specs/2026-10-15-early-extension-addendum.md` (and sections 5/11 of `2026-10-15-solana-runner-tracker-design.md`).

## Global Constraints

- Watch-only: nothing in the API or extension can trade, sign, or send transactions; no buy/sell buttons; no profit claims.
- API binds **127.0.0.1:8790** only; **GET only** (others -> 405); database opened **read-only** (`file:...?mode=ro`, timeout 1 s); **no CORS headers**.
- Mint address = base58, 32-44 chars: `^[1-9A-HJ-NP-Za-km-z]{32,44}$`; anything else -> 400.
- The tracker must keep recording if the API fails (port taken, DB busy): the API logs and retries; it never stops the tracker.
- Extension: Manifest V3, `host_permissions` only `http://127.0.0.1:8790/*`; content scripts only on `https://pump.fun/*` and `https://gmgn.ai/*`; render with `textContent` only (never `innerHTML` with data); no remote code; refresh every 30 s.
- Box label: "No predictions yet -- the tracker is still collecting data."
- Tests first; `python tests/run_all.py` runs the Python tests and `node --test tests/ext/`.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **The tracker's database is busy** (a write in progress) when the API reads -> the API answers 503 JSON quickly and the tracker is never slowed or blocked. (Task 1 test.)
2. **Port 8790 is already taken** -> the tracker keeps recording; the API logs once and retries every 60 s; no crash loop. (Task 2 test.)
3. **pump.fun / GMGN change page without reloading** (single-page apps) -> the box follows the new coin within ~1 s. (Task 3: URL-watch logic in `content.js`, parser tests.)
4. **A hostile page or odd URL** (wrong chain, referral prefix, extra path, unicode) -> no box or a correct one; nothing from the page is ever executed or injected. (Task 3 parser tests; textContent-only rendering.)
5. **Tracker stopped / restarted** -> box and pop-up say "Tracker not running" and recover by themselves on the next refresh. (Task 3 format test; Task 4 live check.)

---

### Task 1: Read-only API (`tracker/api.py`)

**Files:** Create `tracker/api.py`, `tests/test_api.py`; Modify `tracker/config.py` (add `API_PORT = 8790`).

**Interfaces:**
- Produces: `status_info(db_path, now) -> dict` = `{"running": True, "coins_total", "coins_last_hour", "coins_24h", "last_launch": ts|None, "now": now}`.
- Produces: `coin_info(db_path, mint, now) -> dict` = `{"known": False, "mint"}` or `{"known": True, "mint", "name", "symbol", "created", "age_min", "instant": bool, "graduated_at": ts|None, "peak_m5", "last_m5", "last_h1", "dead": bool, "trades_saved", "trade_fetches", "snapshots" (dex checkpoints done), "graded" (0/1/2), "grades": [{"moment", "runner": bool, "mins_to_10x", "peak_x" (peak/entry), "p24"}]}`.
- Produces: `make_server(db_path, port, host="127.0.0.1", clock=time.time) -> ThreadingHTTPServer` (GET `/api/status`, `/api/coin/<mint>`; 400 bad mint; 404 unknown path; 405 non-GET; 503 `{"error": "busy"}` on `sqlite3.OperationalError`; JSON with `Content-Type: application/json`; no `Access-Control-*` headers).

- [ ] **Step 1: Failing tests** `tests/test_api.py` (temp `Store` with coins/checkpoints/grades, then `store.close()`; `make_server(db, 0)` on an ephemeral port in a thread; `urllib.request`):
  `test_status_counts`, `test_known_coin_fields_and_grades` (peak_x = peak/entry, runner bool), `test_unknown_coin`, `test_bad_mint_400`, `test_unknown_path_404`, `test_post_405`, `test_no_cors_header`, `test_read_only` (sha256 of db file unchanged after 20 requests), `test_busy_db_returns_503` (another connection holds `BEGIN EXCLUSIVE`; status code 503 within 3 s).
- [ ] **Step 2: Run** `python tests/test_api.py` -> FAIL (no module).
- [ ] **Step 3: Implement** `tracker/api.py`.
- [ ] **Step 4: Run** `python tests/run_all.py` -> all pass.
- [ ] **Step 5: Commit** "API: read-only local service for the extension".

### Task 2: API thread inside the tracker

**Files:** Modify `tracker/api.py` (add `ApiThread`), `tracker/main.py`; Test `tests/test_main.py`.

**Interfaces:**
- Consumes: `make_server` (Task 1).
- Produces: `ApiThread(db_path, port, log=print)` thread: binds, serves until `stop` is set (`server.shutdown()`); on bind failure (`OSError`) logs once per failure streak and retries every `API_RETRY_S = 60`; `stats = {"requests": n, "bind_failures": n, "up": bool}`.
- `Tracker(..., api_port=API_PORT)`; `self.api = ApiThread(self.dir / "tracker.db", api_port, log)`; `run_forever` starts "api" with the others; `check_threads` revives it; STOP stops it; `status_line` adds `api=up|down`.

- [ ] **Step 1: Failing tests** in `tests/test_main.py`: `test_api_thread_serves_status` (`Tracker(..., api_port=0)`, `start_thread("api")`, GET `/api/status` -> 200; then stop + join), `test_port_taken_tracker_keeps_running` (bind a socket to a port first; `ApiThread` on that port -> `stats["up"] is False`, `bind_failures >= 1`, thread still alive, `tracker.tick()` still works), `test_status_line_shows_api`.
- [ ] **Step 2: Run** -> FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `python tests/run_all.py` -> all pass.
- [ ] **Step 5: Commit** "Tracker: run the read-only API thread".

### Task 3: The extension

**Files:** Create `extension/manifest.json`, `extension/mint.js`, `extension/format.js`, `extension/background.js`, `extension/content.js`, `extension/box.css`, `extension/popup.html`, `extension/popup.js`, `extension/README.md`, `tests/ext/mint.test.cjs`, `tests/ext/format.test.cjs`; Modify `tests/run_all.py` (also run `node --test tests/ext/` when `node` exists).

**Interfaces:**
- `extractMint(url: string) -> string|null` in `mint.js`: `https://pump.fun/coin/<mint>` (any query/hash), `https://gmgn.ai/sol/token/<mint>` and `.../<ref>_<mint>`; validated with the base58 regex; everything else (other paths, other chains like `/bsc/`, other hosts, bad characters) -> null.
- `boxLines(resp, now) -> string[]` in `format.js`, `resp` = `{ok: bool, data: coin_info}`: `ok:false` -> `["Tracker not running"]`; unknown -> `["Not recorded by the tracker (launched before it started, or not a pump.fun launch)."]`; known -> lines for launch age ("Launched 12 min ago" / "3.4 h ago"), "Copycat instant coin" when instant, "Graduated" (+ minutes after launch) or "Not graduated", "Busiest 5 min: N trades", "Trades saved: N", "Snapshots: N", grade lines ("24 h grade: ran 10x after the 2-min mark (best 14.2x)" / "24 h grade: no 10x (best 1.8x)" / "24 h grade: history incomplete" / "24 h grade: after 25.5 h"), and always last "No predictions yet -- the tracker is still collecting data."
- Both files end with `if (typeof module !== "undefined") module.exports = {...}` so Node can test them; content scripts load `mint.js`, `format.js`, `content.js` in that order.
- `background.js`: `chrome.runtime.onMessage` for `{type: "coin", mint}` and `{type: "status"}` -> `fetch("http://127.0.0.1:8790/api/...")` -> `sendResponse({ok, data})` (`return true` for async; network error -> `{ok: false}`).
- `content.js`: every 1 s compares `location.href`; on change -> `extractMint`; null -> remove box; else request + render; refresh every 30 s; header click collapses/expands (remembered in `sessionStorage`).

- [ ] **Step 1: Failing tests** `tests/ext/mint.test.cjs` (pump.fun coin url with query; pump.fun board -> null; gmgn plain; gmgn `ref_` prefix; gmgn `/bsc/token/` -> null; other host -> null; invalid characters -> null; 31-char address -> null) and `tests/ext/format.test.cjs` (not running; unknown; known fresh coin; instant + graduated; graded runner; graded no-runner; incomplete).
- [ ] **Step 2: Run** `node --test tests/ext/` -> FAIL (missing modules).
- [ ] **Step 3: Implement** `mint.js`, `format.js`; then `background.js`, `content.js`, `box.css`, `popup.*`, `manifest.json`, `README.md` (plain install steps: Extensions -> Developer mode -> Load unpacked -> the `extension` folder; how to update/remove).
- [ ] **Step 4: Run** `node --test tests/ext/` and `node --check` on every `.js`; `python tests/run_all.py` -> all pass; validate `manifest.json` parses.
- [ ] **Step 5: Commit** "Extension: early info-only box for pump.fun and GMGN".

### Task 4: Live check, docs, handover

**Files:** Modify `PROGRESS.md`.

- [ ] **Step 1:** After merge, restart the tracker (`stop_tracker.ps1`, `start_tracker.ps1`); `curl http://127.0.0.1:8790/api/status` -> 200 JSON; `curl .../api/coin/<a coin from the last hour>` -> known; from another device/IP it must not be reachable (bound to 127.0.0.1: `netstat` shows `127.0.0.1:8790 LISTENING`, not `0.0.0.0`).
- [ ] **Step 2:** PROGRESS.md: API + extension section (endpoints, how to install/update, that it's info-only).
- [ ] **Step 3:** Commit; tell the owner the install steps.
