# Stage 2a — Clues and Dataset Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn every recorded coin into a row of clues "as known at moment T" (2, 5, 10 min) joined with its 24 h grade, with a proof that no clue ever uses information from after T — so stage 2b can test predictions honestly.

**Architecture:** `tracker/features.py` is a pure function from (coin, its trades, its snapshots, context) to a dict of clues at moment T. `tracker/context.py` keeps rolling knowledge that only ever contains the past (creator history, same-name launches, busy "bot" wallets, wallets that bought earlier runners — available only after those runners were graded). `tracker/dataset.py` sweeps coins in launch order, feeds the context, computes clues, attaches labels, and writes `data/lab/dataset_<from>_<to>.csv.gz`. Read-only on the tracker's data.

**Tech Stack:** Python 3.14 stdlib + pandas (installed) for the CSV; tests are plain scripts (`python tests/run_all.py`).

**Spec:** `docs/superpowers/specs/2026-10-15-solana-runner-tracker-design.md` §7 (clues), §8 (grading), §9 (lab), and the 15 Oct notes in §5 (trades at 10 min + 60-min top-up, copycat instants not fetched, un-fetched early fakes = unlabeled).

## Global Constraints

- **No look-ahead:** a clue at moment T uses only trades with `ts <= created + 60*T`, snapshots with `ts <= created + 60*T`, and context built from events strictly before the coin's launch (proven wallets: only runners whose grade existed, i.e. `created + 25.5 h <= this coin's launch`).
- **No date/hour/weekday clues** (spec §7; one 2026 study's model collapsed on exactly that).
- Moments for 2a: `LAB_MOMENTS = [2, 5, 10]` (trades are complete to 10 min for busy coins; 15/30/60 come later).
- Labels (`label_status`): `graded` (grade row exists: `runner` 0/1), `assumed_no` (not a grading candidate, so counted "did not run" per spec §8), `unlabeled` (an early fake that was never trade-fetched or graded — spec caveat; excluded from tests), `instant` (copycat instant coin; kept, flagged), `incomplete` (`graded = 2`), `pending` (younger than 25.5 h + margin).
- Read-only: the dataset builder opens `tracker.db` with `mode=ro` and only reads day files; it never changes the tracker's data.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; work in a worktree; tests first.

## Review Focus

1. **A coin with trades saved in two fetches** (10-min grab + 60-min top-up, or a spike row + a tracker row) — trades merged once, in order, no duplicates (key: ts, wallet, side, sol, tokens). (Task 3 test.)
2. **Look-ahead through context** — a runner's buyers must not count as "proven" for coins launched before that runner was graded. (Task 2 test.)
3. **Coins with no trades saved at all** (quiet coins) — clues from snapshots and the launch event only; trade clues are `None`, not 0, so "unknown" isn't mistaken for "nobody bought". (Task 1 test.)
4. **Memory on a full week of data** — the builder streams one day file at a time and keeps only per-coin trade arrays for coins in the window. (Task 3 check on the live data copy.)
5. **Odd values** (NaN/None prices, zero SOL, negative or missing fields from DexScreener) — no crash, clue `None`. (Task 1 test.)

---

## File Structure
```
tracker/features.py    clues(coin, trades, snaps, ctx, t_min) -> dict          (pure)
tracker/context.py     Context: creator / name / bot-wallet / proven-wallet knowledge, past-only
tracker/dataset.py     build_dataset(data_dir, out_path, start, end) -> summary; CLI python -m tracker.dataset
research/HYPOTHESES.md stage-2 ideas, written before any results
tests/test_features.py, tests/test_context.py, tests/test_dataset.py
```

### Task 1: Clue calculator (`tracker/features.py`)

**Interfaces:**
- `TRADE = (ts:int, wallet:int, side:"b"|"s", sol:float, tokens:float, price_sol:float, prog:"c"|"a", slot:int|None)`
- `clues(coin: dict, trades: list[TRADE] | None, snaps: list[dict], ctx: dict, t_min: int) -> dict` where `coin` has `created, creator_wallet (int|None), sol_amount, instant, migrated, name, symbol`; `trades` sorted by (ts, slot); `trades is None` means "never fetched"; `snaps` rows `{ts, pairs}`; `ctx` is `Context.at(coin)` output.
- Clues (all `None` when their inputs are unknown):
  - trades: `n_trades, n_buys, n_sells, n_buyers, n_sellers, sol_in, sol_out, net_sol, buy_share` (buys/trades), `price_x` (last price / first trade price), `net_sol_last1m, net_sol_last3m, trades_last1m`;
  - speed: `secs_to_sol5, secs_to_sol10, secs_to_sol20, secs_to_sol40` (cumulative net SOL incl. the creator's launch buy; None if not reached by T), `trades_per_sol` (n_trades / max(net_sol, 0.1));
  - concentration: `top1_share, top5_share, top10_share` (tokens held = bought − sold, over all positive holders);
  - creator: `creator_buy_sol` (`sol_amount`), `creator_sold` (0/1), `creator_sold_share` (tokens sold / creator tokens);
  - snipers: `snipers_2s` (buys with `ts <= created + 2`), `sniper_sol_share`;
  - bots/proven: `bot_trade_share` (trades by `ctx.bot_wallets`), `proven_buyers` (buyers in `ctx.proven_wallets`);
  - context: `creator_launches, creator_graduated, creator_runners, same_name_1h, same_name_6h`;
  - snapshot at or before T (latest): `mc_usd, liq_usd, m5_txns, h1_vol, chg_m5, socials, has_web, boosted`;
  - flags: `instant, graduated_by_t` (migrated ≤ created + 60T), `has_trades` (0/1).

- [ ] **Step 1: Failing tests** `tests/test_features.py`: hand-made coin + trades:
  `test_counts_and_sol` (3 buyers, 1 seller, sums), `test_speed_thresholds` (cumulative net SOL crossing 5 and 10 at known seconds; 20 not reached -> None), `test_concentration` (top1/top5 shares), `test_creator_sold`, `test_snipers_first_2s`, `test_windows_last_1m_3m`, `test_snapshot_latest_before_t` (a later snapshot is ignored), `test_no_trades_means_none_not_zero` (trades=None -> trade clues None, has_trades 0; snapshot clues still filled), `test_bad_values` (NaN price / None fields -> None, no crash), **`test_no_look_ahead`** (for random synthetic coins: clues with all trades/snapshots == clues with inputs cut at T, for T in 2/5/10).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4:** `python tests/run_all.py` → all pass. **Step 5: Commit.**

### Task 2: Past-only context (`tracker/context.py`)

**Interfaces:**
- `Context()` with event feeders (called by the sweep in time order): `add_launch(coin)`, `add_trades(mint, trades)` (wallet activity, kept for the last 60 min), `add_runner(created, early_buyer_wallets)` (becomes visible at `created + 25.5 h`), `add_graduation(creator_wallet, ts)`, and `at(coin) -> dict` = `{bot_wallets: set, proven_wallets: set, creator_launches, creator_graduated, creator_runners, same_name_1h, same_name_6h}` using only events with time `< coin.created`.
- Name normalisation: lowercase, strip non-alphanumerics; same-name = normalised name OR symbol equal.
- Bot wallet: traded in ≥ 5 different coins in the 60 min before the coin's launch.

- [ ] **Step 1: Failing tests**: `test_creator_history_past_only`, `test_same_name_windows`, `test_bot_wallets_window`, **`test_proven_wallets_only_after_grade_time`** (runner launched at t0: its buyers are proven for a coin launched at t0 + 26 h, not at t0 + 2 h).
- [ ] **Steps 2-5** as Task 1.

### Task 3: Dataset builder (`tracker/dataset.py`)

**Interfaces:**
- `load_trades(data_dir, mints) -> dict[mint, list[TRADE]]` — reads `trades/*.jsonl.gz` day files one at a time; merges a coin's rows; dedupes by (ts, wallet, side, sol, tokens); sorts by (ts, slot or 0); `why` and `complete` kept per coin (`trades_complete` = all rows complete).
- `load_snaps(data_dir, mints) -> dict[mint, list[{ts, pairs}]]`.
- `label_for(coin, grades_by_moment, moment, now) -> (label_status, runner|None, peak_x|None, mins_to_10x|None, coarse|None)` per the Global Constraints.
- `build_dataset(data_dir, out_path, start, end, now=time.time()) -> dict` — coins launched in [start, end) in launch order; feeds Context; one row per (coin, moment) for `LAB_MOMENTS` where the coin was alertable (≥1 trade or snapshot by T; quiet coins with no data at T are counted, not written); writes CSV.gz; returns counts by `label_status`, rows, runners per moment, coins with trades, `trades_complete` share.
- CLI: `python -m tracker.dataset [--from YYYY-MM-DD] [--to YYYY-MM-DD]` -> `data/lab/dataset_<from>_<to>.csv.gz` + prints the summary.

- [ ] **Step 1: Failing tests** with a tiny synthetic data dir (Store + day files): `test_trades_merged_once` (Review Focus 1), `test_labels` (graded runner, graded no, assumed_no, unlabeled early fake, instant, incomplete, pending), `test_rows_per_moment_and_summary`, `test_context_fed_in_launch_order` (a creator's second coin sees `creator_launches == 1`).
- [ ] **Steps 2-4.** **Step 5: Live check** on a backup copy of `tracker.db` + the real day files: build 15 Oct; print summary, wall time and peak memory (`tracemalloc`); must finish without error and use < 2 GB.
- [ ] **Step 6: Commit.**

### Task 4: Ideas written before results (`research/HYPOTHESES.md`)

- [ ] Write the stage-2 hypotheses **before** any dataset is looked at for results: each with a name, the clue(s), the direction expected, the moment(s), and the pass rule from spec §9 (≥ 1 runner in 20 above the bar on BOTH check periods with ≥ 30 alerts each, no paper loss, lottery flag). Include: speed (few trades per SOL), distinct buyers, low concentration, creator not selling, few launch-second snipers, low bot share, proven buyers, same-name buzz, socials/website, and one combined model. Mark that the check periods are the LAST ~40% of days and will not be looked at until the learn-period work is frozen.
- [ ] Commit; update PROGRESS.md (stage 2a done, 2b waits for ~7 days of grades).
