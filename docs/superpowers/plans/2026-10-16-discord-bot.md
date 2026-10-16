# Discord Bot for Candle Customers — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A watch-only Discord bot for the owner's existing server with three channels:
- #basic: Running-now posts, one per new coin, labelled "not a prediction";
- #premium: a pinned "no proven callouts yet" note;
- #coin-scan: posting a coin address gets an info reply.

A CA guard removes coin addresses posted anywhere else.

**Architecture:**
- **Pure parts, each tested with made-up data:** address finding, texts, the Running-now queue and its memory, rate limits, data sources, and the message decision logic.
- **A thin `discord.py` layer** (`discord_bot/app.py`) turns decisions into Discord calls.
- The bot reads only the tracker's local API (127.0.0.1:8790) and DexScreener, under its own budget.

**Tech Stack:** Python 3.14; discord.py 2.7.1 (pip); requests; SQLite (stdlib); plain test scripts (`python tests/run_all.py`).

**Spec:** `docs/superpowers/specs/2026-10-16-discord-bot-design.md` (owner approved 16 Oct).

## Global Constraints

- **Labels, verbatim:**
  - Running-now posts: "Already moving -- not a prediction. Not financial advice."
  - Scans: "Information, not a prediction. Not financial advice."
- **Candle brand rule:** no other brands' names or links in any bot text. The words "GMGN", "pump.fun", "DexScreener", "KyberSwap", "honeypot" and "http" never appear in a post, scan or notice.
- **No profit claims.** Scans never show grades or "ran" outcomes.
- **Token:** read only from `discord_bot/secrets/token.txt`; never printed, logged or committed. `discord_bot/secrets/` and `discord_bot/config.json` are git-ignored.
- **The tracker comes first:** only GET `http://127.0.0.1:8790/api/running` (with header `X-Runner-Tracker: 1`) and `/api/coin/<mint>`, with a 5 s timeout.
- **DexScreener:** bot budget 10 calls/min, burst 2 (`tracker.limiter.TokenBucket`); one GET of `https://api.dexscreener.com/tokens/v1/solana/{mint}` per lookup.
- **Running now:**
  - poll every 60 s;
  - a coin is posted at most once per 24 h;
  - at least 120 s between posts;
  - a queued coin older than 900 s is dropped.
- **#coin-scan:**
  - at most 3 addresses per message;
  - 5 scans per user per 60 s;
  - per-coin answer cache 60 s;
  - addresses = base58, 32-44 characters, not inside a longer base58 run;
  - only the first 4,000 characters of a message are read.
- **The guard:**
  - removes a message only for a **known coin**: the address ends in "pump", or the tracker answers `known: true`;
  - exempt: the server owner, the config's admin / mod roles, bots, webhooks and system messages;
  - the notice deletes itself after 10 s.
- **Files:** state in `data/discord/state.db`; status line every 600 s in `data/discord/bot.out`; pid in `data/discord/bot.pid`.
- **Watch-only:** no trading, no wallets, no money. Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; work in a worktree; tests first.

## Review Focus

1. **A message edited to add a coin address after it was posted** (outside #coin-scan) must be removed like a new one. (Task 4 test `test_guard_checks_edits`.)
2. **A restart while coins wait in the Running-now queue:** a coin Discord already accepted is never posted twice, and one Discord rejected is posted later. (Task 2 test `test_restart_never_reposts`.)
3. **The tracker answers HTML, a timeout or garbage:** no crash. Running-now posts nothing that round; scans fall back to DexScreener and say the tracker is offline. (Task 3 test `test_tracker_garbage_is_offline`.)
4. **Webhook or system messages** (no member, no roles) and **direct messages** are ignored, never deleted or scanned. (Task 4 test `test_ignores_webhooks_system_and_dms`.)
5. **A long spam message** with dozens of addresses or 50,000 characters gives at most 3 scans and no slowdown, and a 64-88-character transaction signature is not treated as an address. (Task 1 test `test_caps_and_signatures`.)

---

## File Structure
```
discord_bot/__init__.py, __main__.py   entry: python -m discord_bot
discord_bot/addresses.py               find_addresses(text), looks_like_coin(addr)
discord_bot/texts.py                   running_post(coin), scan_reply(...), notices, pinned notes (plain dicts)
discord_bot/state.py                   State(path): posted coins with times (SQLite)
discord_bot/running.py                 RunningQueue: which coins to post, when
discord_bot/limits.py                  PerKeyLimit (n per window), TtlCache
discord_bot/sources.py                 TrackerClient, DexClient (budget), scan_info(mint)
discord_bot/handlers.py                decide(message) -> list of actions (scan replies, delete + notice, ignore)
discord_bot/config.py                  load_config(dir) -> Config; load_token(dir); clear errors
discord_bot/app.py                     discord.py wiring: intents, events, the 60 s loop, status line, pid
discord_bot/README.md, config.example.json, start_discord.ps1, stop_discord.ps1
tests/test_discord_*.py
```

### Task 1: Addresses and texts (pure)

**Files:**
- Create: `discord_bot/__init__.py`, `discord_bot/addresses.py`, `discord_bot/texts.py`.
- Modify: `.gitignore`: add `discord_bot/secrets/` and `discord_bot/config.json`.
- Test: `tests/test_discord_addresses.py`, `tests/test_discord_texts.py`.

**Interfaces:**
- Produces:
  - **`find_addresses(text: str) -> list[str]`**: unique, in order, at most 3, from the first 4,000 characters.
  - **`looks_like_coin(addr: str) -> bool`**: ends with "pump".
  - **`LABEL_RUNNING`**, **`LABEL_SCAN`**: the Global Constraints' exact strings.
  - **`running_post(coin: dict) -> dict`**: `coin` is an `/api/running` item (keys mint, symbol, name, age_min, mc, change_h1, change_m5, vol_h1, graduated). It returns `{"title", "fields": [(name, value)], "footer"}`, with footer = `LABEL_RUNNING`.
  - **`scan_reply(mint: str, tracker: dict | None, dex: dict | None, notes: list[str]) -> dict`**: the same shape, with footer = `LABEL_SCAN`.
  - **`NOTICE_USE_SCAN = "Please post coin addresses in #coin-scan"`**.
  - **`PIN_BASIC`**, **`PIN_PREMIUM`**: the pinned note texts. PIN_PREMIUM includes "No proven callouts yet".
  - **`BANNED_WORDS = ("gmgn", "pump.fun", "dexscreener", "kyberswap", "honeypot", "http")`**.
- Also `pip install discord.py==2.7.1`; check with `python -c "import discord; print(discord.__version__)"` → `2.7.1`.

- [ ] **Step 1: Failing tests:**
  - `test_finds_solana_addresses`: a text with one `...pump` mint and one 44-character base58 wallet gives both, in order. Base58 never contains 0, O, I or l, so a 40-character string with an "0" is not matched.
  - `test_caps_and_signatures` (Review Focus 5):
    - 10 addresses give 3;
    - an 88-character signature gives `[]`;
    - an address inside a 60-character base58 run gives `[]`;
    - a 50,000-character message finishes in < 50 ms and reads only the first 4,000 characters.
  - `test_looks_like_coin`: `...pump` gives True; a plain wallet gives False.
  - `test_texts_have_labels_and_no_brands`: every text from `running_post`, `scan_reply` (all-None and full inputs), the notice and the pins contains its label (or the pin text) and **none** of the `BANNED_WORDS` (case-insensitive); the contract address appears as a field value.
  - `test_running_post_numbers`: `mc=42649.36` gives "$42.6K"; `change_h1=1274` gives "+1,274%"; `vol_h1=16128.57` gives "$16.1K"; `age_min=23.5` gives "23 min"; `graduated=True` gives "yes".
- [ ] **Step 2:** Run `python tests/test_discord_addresses.py` and `python tests/test_discord_texts.py`. Expected: FAIL (no module).
- [ ] **Step 3:** Implement. Regex on base58 `[1-9A-HJ-NP-Za-km-z]{32,44}` with no base58 character on either side. Money format: K / M with one decimal.
- [ ] **Step 4:** Run both test files, then `python tests/run_all.py`. Expected: PASS; ALL PASSED.
- [ ] **Step 5:** Commit: "Discord bot: address finding and texts (labels, no other brands)".

### Task 2: The Running-now queue and its memory

**Files:** Create `discord_bot/state.py`, `discord_bot/running.py`. Test `tests/test_discord_running.py`.

**Interfaces:**
- Consumes the `/api/running` item shape (Task 1).
- Produces:
  - **`State(path)`**, with `posted_since(mint, since_ts) -> bool`, `mark_posted(mint, ts)` and `close()`. SQLite table `posted(mint TEXT PRIMARY KEY, ts REAL)`.
  - **`RunningQueue(state, once_s=86400, gap_s=120, max_age_s=900)`**, with:
    - `offer(coins: list[dict], now: float) -> None`: queues coins not posted in 24 h and not already queued;
    - `next_due(now) -> dict | None`: the oldest queued coin if `gap_s` has passed since the last accepted post; queued coins older than `max_age_s` are dropped first;
    - `accepted(mint, now)`: Discord took it; it is marked posted and the gap timer resets;
    - `rejected(mint, now)`: it goes back to the front.

- [ ] **Step 1: Failing tests:**
  - `test_once_per_day`: after offering, then `next_due` and `accepted`, the same coin offered again 1 h later is not queued; 25 h later it is.
  - `test_spacing_and_order`: 3 new coins at t: the first is returned at t, none at t+60, the second at t+120.
  - `test_stale_dropped`: a coin queued at t, with a post accepted at t and 9 more coins queued, is dropped before it would be returned at t+901.
  - `test_restart_never_reposts` (Review Focus 2):
    - a coin accepted, then a new `State` on the same file and a new queue: it is not re-queued;
    - a coin rejected stays queued and is returned on the next `next_due`.
- [ ] **Step 2:** Run `python tests/test_discord_running.py`. Expected: FAIL.
- [ ] **Step 3:** Implement. The queue is in memory; only accepted posts are stored, so a crash before Discord accepts means the coin is offered again next round.
- [ ] **Step 4:** Run the file, then `python tests/run_all.py`. Expected: PASS; ALL PASSED.
- [ ] **Step 5:** Commit: "Discord bot: Running-now queue (once a day, 2-minute spacing, 15-minute drop, restart memory)".

### Task 3: Limits and data sources

**Files:** Create `discord_bot/limits.py`, `discord_bot/sources.py`. Test `tests/test_discord_sources.py`.

**Interfaces:**
- Consumes `tracker.limiter.TokenBucket`, `tracker.snapshots.compact_pair`, and `texts.scan_reply` (Task 1).
- Produces:
  - **`PerKeyLimit(n, window_s)`** with `allow(key, now) -> bool`.
  - **`TtlCache(ttl_s)`** with `get(key, now)` and `put(key, value, now)`.
  - **`TrackerClient(base="http://127.0.0.1:8790", session=None)`**, with:
    - `running() -> list[dict] | None`: `None` when offline or the answer is garbage;
    - `coin(mint) -> dict | None`: `None` when offline; `{"known": False}` passes through.
  - **`DexClient(per_min=10, burst=2, session=None)`**, with `token(mint) -> dict | None`: the best pair (most 1-h volume) via `compact_pair`; `None` when out of budget, on errors or when not found; it never waits for budget. A 429 answer blocks the budget for 60 s (`bucket.block_for(60)`).
  - **`scan_info(mint, tracker: TrackerClient, dex: DexClient, cache: TtlCache, now) -> dict`**: an embed via `texts.scan_reply`. Notes:
    - "the tracker is offline right now";
    - "live price data busy, try again in a minute";
    - "old token, not a new launch" (the tracker knows it, it isn't instant, and its first DexScreener pair is > 1 h older than `created`);
    - "graduated";
    - if both sources have nothing: "Not a coin I can find (it may be a wallet address, or too new for price data yet)."
  - **`is_known_coin(addr, tracker) -> bool`**: `looks_like_coin(addr)` or `tracker.coin(addr)["known"]`; an offline tracker (`None`) counts as not known, so the guard still acts on pump addresses.

- [ ] **Step 1: Failing tests,** with a fake `session` returning canned responses:
  - `test_per_key_limit`: 5 allowed, the 6th refused within 60 s, allowed again at +61 s.
  - `test_ttl_cache`: hit at +59 s, miss at +61 s.
  - `test_dex_budget_never_waits`: 3 calls in the same instant give 2 answers and 1 `None`, with no sleep. After a 429, every call gives `None` for 60 s.
  - `test_known_coin_when_tracker_offline`: a pump address gives True and a wallet gives False while `tracker.coin()` is `None`.
  - `test_tracker_garbage_is_offline` (Review Focus 3): HTML, a timeout exception and a non-dict JSON each give `running() is None` and `coin() is None`. `scan_info` then still answers from Dex with the "the tracker is offline right now" note.
  - `test_scan_info_notes`: covers known + graduated; old token; unknown everywhere (the "Not a coin I can find" text); and that a cached answer makes no new calls.
- [ ] **Step 2:** Run `python tests/test_discord_sources.py`. Expected: FAIL.
- [ ] **Step 3:** Implement with `requests`; timeouts are 5 s (tracker) and 10 s (Dex).
- [ ] **Step 4:** Run the file, then `python tests/run_all.py`. Expected: PASS; ALL PASSED.
- [ ] **Step 5:** Commit: "Discord bot: rate limits, tracker and price sources, scan info".

### Task 4: Message decisions (coin-scan and the guard)

**Files:** Create `discord_bot/handlers.py`. Test `tests/test_discord_handlers.py`.

**Interfaces:**
- Consumes Tasks 1 and 3.
- Produces:
  - **`Msg`**: a plain dataclass with `channel`, `parent_channel`, `author_id`, `author_is_bot`, `is_webhook`, `is_system`, `is_dm`, `role_names: set`, `author_is_owner`, `text` and `edited`. The app turns a discord.Message into one.
  - **`Rules`**: a dataclass with `scan_channel`, `exempt_roles: set` and `bot_channels: set`.
  - **`decide(msg, rules, scan, known, user_limit, now) -> list[tuple]`**, where:
    - `scan(mint) -> dict` gives an embed;
    - `known(addr) -> bool`;
    - an action is `("reply", embed)`, `("note", text)`, `("delete",)` or `("notice", text, ttl_s)`.
- Rules:
  - DMs, webhooks, system messages and bots are ignored.
  - A thread counts as its parent channel.
  - **In `scan_channel`:** each address (max 3) gets `("reply", scan(addr))` while `user_limit.allow(author)`. Once over the limit, there is one `("note", "Easy -- 5 scans a minute. Try again shortly.")`. Edits in `scan_channel` are not re-scanned.
  - **Anywhere else:** if the author is exempt (owner or exempt role), nothing happens. Otherwise, if any address is `known`, the actions are `("delete",)` and `("notice", NOTICE_USE_SCAN, 10)`. Edits are checked the same way.

- [ ] **Step 1: Failing tests,** with fakes for `scan`, `known` and the limit:
  - `test_scan_replies`: 2 addresses in #coin-scan give 2 replies; 4 addresses give 3.
  - `test_scan_rate_limit`: the 6th address within a minute gives one note and no reply.
  - `test_guard_removes_known_coins`: a `...pump` address in #general gives delete + notice (ttl 10); a wallet the tracker doesn't know gives `[]`.
  - `test_guard_checks_edits` (Review Focus 1): an edited message adding a pump address in #general gives delete + notice; an edit in #coin-scan gives `[]`.
  - `test_exemptions`: the owner gives `[]`; role "Mod" (exempt) gives `[]`; role "Member" gives delete.
  - `test_ignores_webhooks_system_and_dms` (Review Focus 4): each gives `[]`, even with a pump address.
  - `test_thread_counts_as_parent`: a thread under #coin-scan scans; a thread under #general guards.
- [ ] **Step 2:** Run `python tests/test_discord_handlers.py`. Expected: FAIL.
- [ ] **Step 3:** Implement `decide` as pure code; it calls nothing but its arguments.
- [ ] **Step 4:** Run the file, then `python tests/run_all.py`. Expected: PASS; ALL PASSED.
- [ ] **Step 5:** Commit: "Discord bot: coin-scan replies and the CA guard (decisions only)".

### Task 5: Discord wiring, config, scripts, README, health

**Files:**
- Create: `discord_bot/config.py`, `discord_bot/app.py`, `discord_bot/__main__.py`, `discord_bot/config.example.json`, `discord_bot/README.md`, `start_discord.ps1`, `stop_discord.ps1`.
- Modify: `PROGRESS.md`, plus Workspace `WATCHDOG.md` section 3 and `AFTER-RESTART.md` (saved; outside this repo).
- Test: `tests/test_discord_app.py`.

**Interfaces:**
- Consumes Tasks 1-4.
- Produces:
  - **`load_config(dir) -> Config`**, with fields `guild_id`, `channels` (basic, premium, coin_scan), `premium_role`, `exempt_roles` and `test_channel`. Missing or empty values raise `ConfigError` naming the field in plain words.
  - **`load_token(dir) -> str`**: raises `ConfigError("Put the bot token in discord_bot/secrets/token.txt")`. The token is never printed.
  - **`Runner`**: the non-Discord core, testable. It holds a `RunningQueue`, `TrackerClient`, `DexClient`, `TtlCache`, `PerKeyLimit` and `State`, with:
    - `tick(now) -> list[("post", channel, embed)]` (one 60 s round);
    - `status_line(now) -> str`, which has posts, scans, removals, queue length, tracker up/down and the last error, and never the token.
  - **`app.main()`**:
    - intents: guilds, guild_messages, message_content;
    - events: `on_message` and `on_message_edit` → `decide` → execute the actions;
    - a 60 s loop → `Runner.tick` → send; mark accepted or rejected;
    - on start, pin `PIN_BASIC` / `PIN_PREMIUM` if not already pinned (found by text);
    - `--test-channel` mode sends everything to `test_channel` only (for the dry run);
    - missing permission is logged once an hour; it never crashes;
    - every removal is logged in `bot.out` (author id, channel, the address); the token is never logged.
  - **Scripts:** `start_discord.ps1` / `stop_discord.ps1` mirror `start_tracker.ps1` / `stop_tracker.ps1` (pid in `data/discord/bot.pid`; out / err in `data/discord/`; refuses to start a second copy).

- [ ] **Step 1: Failing tests** (no Discord needed):
  - `test_config_errors`: missing file; missing `channels.coin_scan` (the message names it); a missing token file gives the token message; a present token isn't in any `repr()` or status line.
  - `test_runner_tick_posts_and_spacing`: a fake tracker with 2 coins gives tick at t one post and tick at t+60 none; with t+120 accepted, the next tick posts the second.
  - `test_runner_tracker_offline_posts_nothing`: `running()` None gives no posts, and the status says "tracker: offline".
  - `test_runner_test_channel_mode`: every post goes to `test_channel`.
  - `test_scripts_exist_and_gitignore`: `start_discord.ps1` and `stop_discord.ps1` exist, and `.gitignore` lists `discord_bot/secrets/` and `discord_bot/config.json`.
- [ ] **Step 2:** Run `python tests/test_discord_app.py`. Expected: FAIL.
- [ ] **Step 3:** Implement. `app.py` stays thin: the decisions live in `handlers` / `Runner`, and `app.py` only maps actions to `message.reply(embed=...)`, `message.delete()` and `channel.send(..., delete_after=10)`.
  - **README:** the owner's click-by-click:
    - create the application and bot in the Discord Developer Portal;
    - turn on Message Content Intent;
    - copy the token into `discord_bot/secrets/token.txt`;
    - invite URL scopes `bot`, with permissions View Channels, Send Messages, Embed Links, Read Message History and Manage Messages;
    - make `#basic` / `#premium` read-only for @everyone, premium visible only to the Premium role, `#coin-scan` open;
    - fill `config.json` from the example;
    - run `start_discord.ps1 -TestChannel` for the dry run.
  - **Health:** WATCHDOG.md section 3 gains the bot line (pid `data/discord/bot.pid`, a status line < 15 min old, `bot.err` empty; restart with `start_discord.ps1` only if not running, and only once the owner has set it up). AFTER-RESTART.md gains the start line. PROGRESS.md gets the stage note.
- [ ] **Step 4:** Run `python tests/test_discord_app.py`, then `python tests/run_all.py`, then `python -m discord_bot --check`, which validates config and token presence and prints a plain checklist without connecting. Expected: PASS; ALL PASSED; without config, `--check` prints what's missing.
- [ ] **Step 5:** Commit: "Discord bot: wiring, config, start/stop scripts, README, health lines".

### Task 6: Dry run with the owner (gated: needs the owner's setup)

- [ ] **Step 1:** Give the owner the README steps. The owner creates the bot, pastes the token and fills `config.json`; Claude never sees or types the token.
- [ ] **Step 2:** Run `python -m discord_bot --check`. Expected: all ticks.
- [ ] **Step 3:** Run `start_discord.ps1 -TestChannel`. In the private test channel:
  - a Running-now post appears with the label;
  - the owner posts a pump CA, which gets a scan reply;
  - the owner (non-exempt test account, or temporarily no exempt role) posts a CA in another channel, which is removed plus a notice that vanishes after 10 s;
  - `bot.out` has a status line.

  Screenshots or the owner's confirmation are the evidence.
- [ ] **Step 4:** With the owner's OK, restart without `-TestChannel` (live channels). Add the bot to the hourly health check (re-create the cron prompt with the bot line). Commit the PROGRESS note.

## Not in this plan (rulings for the ledger)
- **Callouts in #basic / #premium** come with stage 3 (live alerts). The bot posts only the pinned notes there for now.
- **Automatic Premium role** (candled.wtf "Connect Discord") is sub-project 2, and app linking is sub-project 3, after Candle accounts are switched on. The owner gives the Premium role by hand until then.
- **The VPS move** is a later, separate decision.
