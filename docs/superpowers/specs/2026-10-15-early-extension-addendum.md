# Addendum: early info-only browser extension (15 Oct 2026)

Adds to `2026-10-15-solana-runner-tracker-design.md` (sections 5 `api.py`/`extension/`, 11, 14). Owner, 15 Oct:
build an **early, info-only** version of the stage-4 extension now; alert pings and scores are added in stage 4.
Sites: **pump.fun and GMGN** coin pages. Watch-only, as always: nothing in it can trade.

## What the owner sees
- **On a coin page** (`pump.fun/coin/<address>`, `gmgn.ai/sol/token/<address>`, incl. GMGN's `<ref>_<address>` links):
  a small box in the bottom-right corner with what the tracker knows about that coin:
  launch time and age; "copycat instant coin" flag; graduated or not (and when); busiest 5 minutes (trades);
  trades saved; snapshot count; 24 h grade once it exists (runner yes/no per alert moment, best multiple).
  A coin the tracker never saw (launched before it started, or another launchpad) says so. If the tracker isn't
  running, the box says "Tracker not running". It can be collapsed. Label: "No predictions yet -- the tracker is
  still collecting data."
- **Toolbar pop-up:** is the tracker running, coins recorded in the last hour / today, last launch seen.
- No numbers are presented as advice; no buy/sell buttons; no profit claims.

## How it works
- **`tracker/api.py`** -- a tiny read-only web service inside the tracker process (its own thread, revived like the
  others), on **127.0.0.1:8790 only** (never the network). It opens `tracker.db` **read-only** (its own connection,
  `mode=ro`) per request. Endpoints (GET only, JSON):
  - `/api/status` -> running, started, coins last hour / today, last launch time.
  - `/api/coin/<mint>` -> the coin's facts above, or `{"known": false}`.
  - anything else -> 404; a malformed address -> 400.
  No CORS headers, so ordinary web pages can't read it; only the extension can (it has host permission).
- **`extension/`** -- Chrome/Edge Manifest V3, loaded unpacked (owner-only, never published):
  - `background.js` fetches from the API (extensions with host permission aren't blocked by CORS) and answers the
    content script; `content.js` reads the coin address from the URL (also when these single-page sites change
    page without reloading), asks the background, and draws the box with `textContent` only (no HTML injection);
    refreshes every 30 s while the page is open. `popup.html/js` shows the status.
  - The address parser lives in `extension/mint.js`, tested with Node (`node --test`).
- The owner installs it once (Chrome/Edge -> Extensions -> Developer mode -> Load unpacked -> `extension` folder);
  written steps in `extension/README.md`.

## Testing
Python tests for every endpoint against a temporary database (known coin, unknown coin, graded coin, bad address,
404, read-only: the database is unchanged after requests), the API thread starting/stopping with the tracker, and
Node tests for the address parser (pump.fun, GMGN, GMGN referral links, non-coin pages). Then a live check with
`curl` against the running tracker, a fresh review, and the owner loads it.
