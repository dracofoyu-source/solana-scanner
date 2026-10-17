import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import gzip
import json
import random
import tempfile
from datetime import datetime, timezone
import pandas as pd
from tests._t import run
import collections
import copy
import hashlib
import tracker.dataset as ds
from tracker.config import GRADE_GIVE_UP_H
from tracker.context import Context
from tracker.dataset import (CLUE_COLUMNS, COLUMNS, NO_WALLET_ID, _read, build_dataset, coin_basis, counts_as_graduation,
                             creator_wallet_id, feed_launch, feed_runner, feed_trades, grade_times, is_runner,
                             load_snaps, load_trades, row_for, seen_times, trade_gate)
from tracker.features import SNAP_KEYS, TRADE_KEYS, clues
from tracker.store import Store

DAY0 = datetime(2026, 10, 16, tzinfo=timezone.utc).timestamp()      # after the 15 Oct trade-schedule change (era v2)
NOW = DAY0 + 3 * 86400


def mint(tag):
    return (tag + "1" * 44)[:44]                                    # in the 1-in-10 sample: A, F, L, U, Y


def day(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")


def gz(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "at", encoding="utf-8") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows)


def tr(created, sec, wallet, side="b", sol=1.0, tokens=100.0, slot=None):
    return [int(created + sec), wallet, side, sol, tokens, 1e-8 * (1 + sec / 100), "c",
            slot if slot is not None else int((sec + 5) * 1000)]


def fetch(m, created, trades, age=10, at=640, complete=True, why="busy"):
    return {"mint": m, "age": age, "fetched": created + at, "complete": complete, "why": why, "new": trades}


def snap_row(m, created, sec, m5=40):
    return {"mint": m, "age": sec // 60, "ts": created + sec, "pairs": [{"dex": "pumpfun", "mc": 9000, "fdv": 9000,
            "tx": {"m5": {"buys": m5, "sells": 1}}, "vol": {"h1": 500}, "chg": {"m5": 3}, "web": 0, "soc": [], "boost": None,
            "px": "0.0015", "pxn": "0.00001",
            "pc": (created - 0.5) * 1000}]}


def grade(runner, coarse=0):
    return {"alertable": 1, "entry": 1.0, "peak": 12.0 if runner else 2.0, "runner": runner, "mins_to_10x": 15.0 if runner else None,
            "dip": 0.9, "p24": 0.5, "coarse": coarse, "graduated": 0, "instant": 0}


def fixture():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    root = pathlib.Path(d.name)
    s = Store(root)
    t0 = DAY0 + 3600
    coins = {
        "R": dict(created=t0, creator="CR", trades_saved=5, graded=1, peak_m5=80, trade_fetches=1),
        "N": dict(created=t0 + 60, creator="CR", trades_saved=5, graded=1, peak_m5=50, trade_fetches=1),
        "Q": dict(created=t0 + 120, creator="CQ", peak_m5=3),
        "F": dict(created=t0 + 180, creator="CF", peak_m5=40),                     # early fake in the sample, fetch lost
        "I": dict(created=t0 + 240, creator="CI", instant=1, migrated=t0 + 240.2, peak_m5=0),
        "X": dict(created=t0 + 300, creator="CX", trades_saved=3, graded=2, peak_m5=60, trade_fetches=1),
        "P": dict(created=NOW - 3600, creator="CP", trades_saved=3, peak_m5=60, trade_fetches=1),
        "O": dict(created=t0 + 360, creator="CO", trades_saved=3, peak_m5=60, trade_fetches=1),   # old token, seen as new
        "U": dict(created=t0 + 420, creator="CU", peak_m5=60),                                     # old pair on DexScreener
        "K": dict(created=t0 + 480, creator="CK", trades_saved=2, graded=1, peak_m5=41, trade_fetches=1),  # busy only at 10 min
        "L": dict(created=t0 + 540, creator="CL", peak_m5=11),                                     # K's twin that faded
        "A": dict(created=t0 + 600, creator="CA", trades_saved=2, graded=1, peak_m5=41, trade_fetches=1),  # sampled early fake
        "B": dict(created=t0 + 660, creator="CB", peak_m5=41),                                     # early fake, not sampled
        "C": dict(created=t0 + 720, creator="CC", trades_saved=2, graded=1, peak_m5=900, trade_fetches=1), # capped download
        "G": dict(created=t0 + 780, creator="CG", trades_saved=2, graded=1, peak_m5=41, trade_fetches=1),  # covered to 5 min
        "V": dict(created=t0 + 840, creator="CV", trades_saved=1, peak_m5=41, trade_fetches=1),  # candidate, never graded
        "W": dict(created=t0 + 900, creator="CW", peak_m5=0),                                     # nothing ever seen
    }
    for tag, c in coins.items():
        s.add_coin({"mint": mint(tag), "name": f"name {tag}", "symbol": tag, "sol_amount": 1.0, **c})
    for tag in "RAKCG":
        for m in (2, 5, 10):
            s.put_grade(mint(tag), m, grade(1 if tag == "R" else 0))
    s.put_grade(mint("N"), 2, grade(0)); s.put_grade(mint("N"), 5, grade(0))
    ids = s.wallet_ids(["CR", "w1", "w2"])
    s.close()
    cr = coins["R"]["created"]
    # R's trades arrive in two fetches that overlap by one trade (10-min grab + 60-min top-up)
    gz(root / "trades" / f"{day(cr)}.jsonl.gz", [
        fetch(mint("R"), cr, [tr(cr, -1, ids[0]), tr(cr, 20, ids[1]), tr(cr, 200, ids[2])]),
        fetch(mint("R"), cr, [tr(cr, 200, ids[2]), tr(cr, 900, ids[1], "s")], age=60, at=3640)])
    for tag in ("N", "X", "P", "K", "A", "G", "C"):
        c = coins[tag]["created"]
        rows = [tr(c, -1, ids[0] if tag == "N" else 99), tr(c, 30, 5)]
        kw = {"why": "sample"} if tag == "A" else {"at": 300} if tag == "G" else {}
        if tag == "C":                                                  # newest-first grab capped: its first 6.5 min are lost
            rows, kw = [tr(c, 400, 5), tr(c, 500, 6)], {"complete": False}
        gz(root / "trades" / f"{day(c)}.jsonl.gz", [fetch(mint(tag), c, rows, **kw)])
    c = coins["O"]["created"]                                          # traded 20 min before the "launch" we saw
    gz(root / "trades" / f"{day(c)}.jsonl.gz", [fetch(mint("O"), c, [tr(c, -1200, 7), tr(c, 30, 5)])])
    quiet = {"Q": 2, "K": 10, "L": 10}
    for tag, c in coins.items():
        if tag == "W":
            continue
        row = snap_row(mint(tag), c["created"], 60, m5=quiet.get(tag, 40))
        if tag == "U":
            row["pairs"][0]["pc"] = (c["created"] - 400 * 86400) * 1000
        gz(root / "snapshots" / f"{day(c['created'])}.jsonl.gz", [row])
    for tag, m5 in (("K", 40), ("L", 5), ("A", 3), ("B", 3)):          # the 10-minute snapshot
        gz(root / "snapshots" / f"{day(coins[tag]['created'])}.jsonl.gz", [snap_row(mint(tag), coins[tag]["created"], 600, m5)])
    return d, root


def built(**kw):
    d, root = fixture()
    out = root / "lab" / "ds.csv.gz"
    summary = build_dataset(root, out, DAY0, NOW, now=NOW, **kw)
    df = pd.read_csv(out)
    row = lambda tag, m: df[(df["mint"] == mint(tag)) & (df["moment"] == m)].iloc[0]   # noqa: E731
    return d, summary, df, row


def test_trades_merged_once():
    d, root = fixture()
    trades, meta = load_trades(root, {mint("R")})
    assert len(trades[mint("R")]) == 4                                 # 5 rows saved, one overlap
    assert [x[0] for x in trades[mint("R")]] == sorted(x[0] for x in trades[mint("R")])
    cr = DAY0 + 3600
    assert meta[mint("R")]["seen_at"] == [cr + 640, cr + 640, cr + 640, cr + 3640]   # the overlap: its first download
    assert meta[mint("R")]["why"] == ["busy"]
    assert [(f[0], f[1], f[2]) for f in meta[mint("R")]["fetches"]] == [(cr + 640, True, 10), (cr + 3640, True, 60)]


def test_trade_dated_by_the_download_that_had_it():
    """A trade that turns up only in the 60-minute top-up, though it happened before the 10-minute grab, was not
    known at the 10-minute grab: it is dated to the top-up (no look-ahead into the bot-wallet window)."""
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    root = pathlib.Path(d.name)
    c = DAY0 + 3600
    gz(root / "trades" / f"{day(c)}.jsonl.gz", [fetch(mint("Z"), c, [tr(c, 5, 1)]),
                                                fetch(mint("Z"), c, [tr(c, 6, 2), tr(c, 700, 3)], age=60, at=3640)])
    trades, meta = load_trades(root, {mint("Z")})
    assert [x[1] for x in trades[mint("Z")]] == [1, 2, 3]
    assert meta[mint("Z")]["seen_at"] == [c + 640, c + 3640, c + 3640]
    assert seen_times(trades[mint("Z")], meta[mint("Z")]["fetches"]) == [c + 640, c + 640, c + 3640]   # the old dating


def test_late_trade_doesnt_make_a_bot_early():
    """Wallet 500 trades in 5 coins, but coin A5's trade only turns up in its 60-minute top-up. Coin Z, launched
    between the 10-minute grabs and that top-up, must not see 500 as a bot yet (it was in only 4 coins we knew)."""
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    root = pathlib.Path(d.name)
    t = DAY0 + 3600
    s = Store(root)
    for i in range(5):
        s.add_coin({"mint": mint(f"A{i}"), "created": t + 10 * i, "creator": f"CA{i}", "name": f"a{i}", "symbol": f"A{i}",
                    "sol_amount": 1.0, "trades_saved": 1, "peak_m5": 60, "trade_fetches": 1})
    z = t + 700
    s.add_coin({"mint": mint("Z"), "created": z, "creator": "CZ", "name": "zed", "symbol": "Z", "sol_amount": 1.0,
                "trades_saved": 2, "peak_m5": 60, "trade_fetches": 1})
    s.close()
    rows = []
    for i in range(4):
        c = t + 10 * i
        rows.append(fetch(mint(f"A{i}"), c, [tr(c, 5, 500)]))
    c4 = t + 40
    rows += [fetch(mint("A4"), c4, [tr(c4, 3, 501)]),                              # 10-min grab: 500's trade missing
             fetch(mint("A4"), c4, [tr(c4, 5, 500)], age=60, at=3640)]             # ...it turns up an hour later
    rows.append(fetch(mint("Z"), z, [tr(z, 0, 600), tr(z, 30, 500)]))
    gz(root / "trades" / f"{day(t)}.jsonl.gz", sorted(rows, key=lambda r: r["fetched"]))
    gz(root / "snapshots" / f"{day(t)}.jsonl.gz", [snap_row(mint("Z"), z, 60)])
    out = root / "lab" / "late.csv.gz"
    build_dataset(root, out, DAY0, NOW, now=NOW)
    df = pd.read_csv(out)
    zr = df[(df["mint"] == mint("Z")) & (df["moment"] == 10)].iloc[0]
    assert zr["n_trades"] == 2 and zr["bot_trade_share"] == 0            # with the old dating it was 0.5


def test_repeat_trades_in_one_fetch_kept():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    root = pathlib.Path(d.name)
    c = DAY0 + 3600
    bot = [tr(c, 5, 42, slot=7001), tr(c, 5, 42, slot=7002), tr(c, 5, 42, slot=7003)]   # 3 identical bot buys, 1 second
    gz(root / "trades" / f"{day(c)}.jsonl.gz", [fetch(mint("Z"), c, bot + [tr(c, 9, 1)]),
                                                fetch(mint("Z"), c, [tr(c, 9, 1), tr(c, 700, 2)], age=60, at=3640)])
    trades, _ = load_trades(root, {mint("Z")})
    assert len(trades[mint("Z")]) == 5                                 # all 3 bot buys + 2, the overlap once


def test_labels_and_rows():
    d, summary, df, row = built()
    lab = {(r["mint"][:1], r["moment"]): (r["label_status"], r["runner"]) for _, r in df.iterrows()}
    assert lab[("R", 2)] == ("graded", 1) and lab[("N", 2)] == ("graded", 0)
    assert lab[("Q", 2)][0] == "assumed_no" and lab[("Q", 2)][1] == 0
    assert lab[("F", 2)][0] == "unlabeled"                             # early fake never fetched or graded
    assert lab[("I", 2)][0] == "instant" and lab[("X", 2)][0] == "incomplete" and lab[("P", 2)][0] == "pending"
    assert summary["rows"] == len(df) and summary["labels"]["graded"] == len(df[df.label_status == "graded"])
    assert set(df["moment"]) == {2, 5, 10} and list(df.columns) == COLUMNS and "has_trades" not in df.columns
    r2 = row("R", 2)
    assert r2["n_trades"] == 2 and r2["meta_why"] == "busy" and r2["meta_era"] == "v2"


def test_old_tokens_marked_not_new():
    d, summary, df, row = built()
    assert row("O", 2)["label_status"] == "not_new"                    # first trade 20 min before the launch
    assert row("U", 2)["label_status"] == "not_new"                    # its DexScreener pair is 400 days old
    assert row("R", 2)["label_status"] == "graded" and row("Q", 2)["label_status"] == "assumed_no"
    assert summary["labels"]["not_new"] == len(df[df.label_status == "not_new"])


def test_trade_clues_only_when_known_at_t():
    d, summary, df, row = built()
    assert pd.isna(row("K", 2)["n_trades"]) and pd.isna(row("L", 2)["n_trades"])    # twins at 2 min: no trade clues
    assert row("K", 2)["busy_by_t"] == 0 and row("L", 2)["busy_by_t"] == 0
    assert row("K", 10)["busy_by_t"] == 1 and row("K", 10)["n_trades"] == 2         # busy by 10 min: now they count
    assert pd.isna(row("L", 10)["n_trades"])
    assert row("R", 2)["busy_by_t"] == 1 and row("R", 2)["n_trades"] == 2


def test_trade_clues_need_full_coverage():
    d, summary, df, row = built()
    for m in (2, 5, 10):                                               # capped grab: the coin's start is missing
        assert pd.isna(row("C", m)["n_trades"]) and row("C", m)["meta_trades_ok"] == 0
    assert row("G", 5)["n_trades"] == 2 and row("G", 5)["meta_trades_ok"] == 1     # fetched at 5 min: covers 2 and 5
    assert pd.isna(row("G", 10)["n_trades"]) and row("G", 10)["meta_trades_ok"] == 0
    assert pd.isna(row("Q", 2)["meta_trades_ok"])                      # not busy: not in the trade group at all


def test_design_weights():
    d, summary, df, row = built()
    w = {tag: row(tag, 2)["meta_weight"] for tag in "RQKLAFBI"}
    assert w == {"R": 1, "Q": 1, "K": 1, "L": 1, "A": 10, "F": 0, "B": 0, "I": 0}
    assert row("A", 2)["n_trades"] == 2                                # the sampled early fake has its trades from launch
    assert pd.isna(row("B", 2)["n_trades"]) and pd.isna(row("F", 2)["n_trades"])


def test_old_era_has_no_trade_clues():
    d, summary, df, row = built(v2_from=NOW + 1)                       # every coin launched before the schedule change
    assert df["n_trades"].isna().all() and set(df["meta_era"]) == {"v1"} and (df["meta_weight"] == 0).all()


def test_clue_columns_whitelist():
    c = clues({"mint": "m", "created": 0}, [], [], {}, 2)
    assert set(c) - {"t_min", "has_trades"} == set(CLUE_COLUMNS) - {"busy_by_t"}
    assert not {"mint", "created", "moment", "label_status", "runner", "peak_x", "has_trades"} & set(CLUE_COLUMNS)
    assert not [k for k in CLUE_COLUMNS if k.startswith("meta_")]


def test_snapshots_slimmed_without_changing_clues():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    root = pathlib.Path(d.name)
    created = DAY0 + 3600
    full = {"dex": "raydium", "pair": "P" * 44, "px": "0.0001", "pxn": "0.000001", "mc": 50000, "fdv": 52000, "liq": 9000,
            "tx": {"m5": {"buys": 30, "sells": 9}, "h1": {"buys": 300, "sells": 90}, "h24": {"buys": 900, "sells": 400}},
            "vol": {"m5": 100, "h1": 2000, "h24": 9000}, "chg": {"m5": 12.5, "h1": 40}, "pc": (created + 5) * 1000,
            "web": 1, "soc": ["twitter", "telegram"], "img": True, "boost": 10, "labels": ["CLMM"]}
    other = dict(full, dex="pumpfun", mc=1, vol={"h1": 99999})
    row = {"mint": mint("S"), "age": 1, "ts": created + 60, "pairs": [other, full, "junk"]}
    gz(root / "snapshots" / f"{day(created)}.jsonl.gz", [row])
    snaps = load_snaps(root, {mint("S")})
    pairs = snaps[mint("S")][0]["pairs"]
    assert set(pairs[1]) == {"dex", "mc", "fdv", "liq", "pc", "tx", "vol", "chg", "soc", "web", "boost", "img", "px", "pxn"}
    assert pairs[1]["tx"] == {"m5": {"buys": 30, "sells": 9}} and pairs[1]["vol"] == {"h1": 2000} and len(pairs) == 2
    coin = {"mint": mint("S"), "created": created}
    assert clues(coin, None, snaps[mint("S")], {}, 2) == clues(coin, None, [row], {}, 2)


def test_damaged_gzip_member_skipped():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    rnd = random.Random(7)
    member = lambda lo: gzip.compress(b"".join(                                         # noqa: E731
        json.dumps({"i": i, "pad": "%040x" % rnd.getrandbits(160)}).encode() + b"\n" for i in range(lo, lo + 200)))
    m1, m2, m3 = member(0), member(1000), member(2000)
    for cut in [5] + [len(m2) * pct // 100 for pct in (3, 15, 40, 60, 85, 99)]:   # bytes of member 2 written before the cut
        p = pathlib.Path(d.name) / f"c{cut}.jsonl.gz"
        p.write_bytes(m1 + m2[:cut] + m3)                              # power cut mid-member, then the restart appends more
        problems = {}
        got = [r["i"] for r in _read(p, problems)]
        assert got[:200] == list(range(200)) and got[-200:] == list(range(2000, 2200)), cut
        mid = got[200:-200]
        assert mid == list(range(1000, 1000 + len(mid))), cut          # a clean start of member 2, nothing made up
        assert problems == {"damaged": 1}, (cut, problems)
    p.write_bytes(m1 + m2[:len(m2) // 2])                              # cut in the last member: keep what was written
    got = [r["i"] for r in _read(p)]
    assert got[:200] == list(range(200)) and got[200:] == list(range(1000, 1000 + len(got) - 200)) and len(got) > 200


def test_context_fed_in_launch_order():
    d, summary, df, row = built()
    n2 = row("N", 2)
    assert n2["creator_launches"] == 1                                 # R came first from the same creator
    assert n2["proven_buyers"] == 0                                    # R's grade wasn't known yet (25.5 h rule)


def test_grade_failed_label():
    d, summary, df, row = built()
    assert row("V", 2)["label_status"] == "pending"                    # 71 h old: its grade may still come
    d, root = fixture()
    out = root / "lab" / "late.csv.gz"
    build_dataset(root, out, DAY0, NOW, now=NOW + 20 * 3600)
    late = pd.read_csv(out)
    assert late[(late["mint"] == mint("V")) & (late["moment"] == 2)].iloc[0]["label_status"] == "grade_failed"


def test_money_columns_and_quiet_count():
    d, summary, df, row = built()
    r2 = row("R", 2)
    assert r2["meta_entry_sol"] == 1.0 and r2["meta_p24_x"] == 0.5 and r2["meta_sol_usd"] == 150.0
    assert pd.isna(r2["meta_migrated_s"])
    assert row("I", 2)["meta_migrated_s"] == 0.2
    assert summary["quiet_skipped"] == 3 and not (df["mint"] == mint("W")).any()


def test_grade_and_seen_times():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    root = pathlib.Path(d.name)
    m = mint("R")
    gz(root / "candles" / "2026-10-17.jsonl.gz", [{"mint": m, "interval": "1m", "fetched": DAY0 + 54000, "candles": []},
                                                  {"mint": m, "interval": "5m", "fetched": DAY0 + 92000, "candles": []}])
    assert grade_times(root) == {m: DAY0 + 92000}
    fetches = [(640, True, 10, "busy"), (3640, True, 60, "busy")]
    assert seen_times([(100, 1, "b"), (700, 2, "b")], fetches) == [640, 3640]


def test_odd_snapshot_shapes_dont_stop_the_build():
    d, root = fixture()
    c = DAY0 + 3600
    gz(root / "snapshots" / f"{day(c)}.jsonl.gz", [{"mint": mint("Q"), "age": 3, "ts": c + 125, "pairs": [
        {"dex": "pumpfun", "tx": "junk", "vol": [1], "chg": 5, "mc": 100}, "not a pair"]}])
    out = root / "lab" / "odd.csv.gz"
    build_dataset(root, out, DAY0, NOW, now=NOW)                      # no crash
    df = pd.read_csv(out)
    assert (df["mint"] == mint("Q")).any()


# ---------------------------------------------------------------- stage 3: the lab and live alerts share one row builder
# 818d28f (before the split) was 17c4ea69...; changed on purpose by creator_wallet_id (creators without a wallet id)
FIXTURE_CSV_SHA256 = "a55f198a346f4d84907b32bcf33f707b49b078e66f494f901076d4234144a6b3"
BATCH_ONLY = {"mint", "created", "moment", "label_status", "runner", "peak_x", "mins_to_10x", "coarse", "meta_why",
              "meta_entry_sol", "meta_p24_x", "meta_migrated_s"}


def _same(csv_value, value):
    return (value is None and pd.isna(csv_value)) or csv_value == value


def _recorded_build():
    """The batch build with every Context.at() answer recorded: {mint: (coin as the batch saw it, copy of known)}."""
    seen = {}

    class Recording(Context):
        def at(self, coin):
            known = super().at(coin)
            seen[coin["mint"]] = (dict(coin), copy.deepcopy(known))   # its sets are live views: keep a copy
            return known

    real, ds.Context = ds.Context, Recording
    try:
        d, summary, _, _ = built()
    finally:
        ds.Context = real
    root = pathlib.Path(d.name)
    df = pd.read_csv(root / "lab" / "ds.csv.gz", float_precision="round_trip")   # exact floats, not pandas' fast ones
    return d, root, summary, df, seen


def _live_replay(root, coins, moment, score_delay=0):
    """Feed one Context the way a live tracker will -- events in time order, each coin scored at created + moment
    (+ score_delay) in launch order, judged old only on what it has by then -- and return {mint: (known, row)}."""
    fetch_rows = [r for p in ds._files(root, "trades") for r in _read(p)]
    all_snaps = load_snaps(root, {c["mint"] for c in coins})
    db = ds._ro(root / "tracker.db")
    grades = collections.defaultdict(dict)
    for g in db.execute("SELECT * FROM grades ORDER BY audit DESC"):
        grades[g["mint"]][g["moment"]] = dict(g)
    db.close()
    gtimes = grade_times(root)
    by_mint = {c["mint"]: c for c in coins}
    ev = [(c["created"] + 60 * moment + score_delay, 3, i, "score", c["mint"]) for i, c in enumerate(coins)]
    ev += [(f["fetched"], 0, j, "fetch", f) for j, f in enumerate(fetch_rows)]
    for m, c in by_mint.items():
        if is_runner(grades.get(m, {})):
            ev.append((gtimes.get(m, c["created"] + GRADE_GIVE_UP_H * 3600), 1, 0, "runner", m))
        if counts_as_graduation(c):
            ev.append((c["migrated"], 2, 0, "grad", m))
    ev.sort(key=lambda e: e[:3])
    ctx, out, fed, old = Context(), {}, {}, set()
    have, recs, waiting = collections.defaultdict(list), collections.defaultdict(list), collections.defaultdict(list)
    for t, _, _, kind, x in ev:
        if kind == "fetch":
            m, c = x["mint"], by_mint[x["mint"]]
            new = [tuple(r) for r in x.get("new") or []]
            rec = (x["fetched"], bool(x.get("complete")), x.get("age"), x.get("why"))
            have[m] = sorted(have[m] + new, key=lambda r: (r[0], r[7] or 0))
            recs[m].append(rec)
            if m in old or ds.is_old(c, have[m], [s for s in all_snaps.get(m, []) if s["ts"] <= t]):
                old.add(m)                                    # the download that shows an old token: never fed
            elif m in fed:
                feed_trades(ctx, c, new, [rec[0]] * len(new))
            else:
                waiting[m].append((new, rec))                 # fed once the coin itself has been judged
        elif kind == "runner":
            feed_runner(ctx, by_mint[x], have[x], t)
        elif kind == "grad":
            if x in fed and fed[x] < t:
                ctx.add_graduation(by_mint[x].get("creator"), by_mint[x]["migrated"])
        else:
            m, c = x, by_mint[x]
            snaps_now = [s for s in all_snaps.get(m, []) if s["ts"] <= t]
            known = ctx.at(c)
            row = row_for(c, have[m] or None, snaps_now, known, moment, coin_basis(c, recs[m], snaps_now))
            out[m] = (copy.deepcopy(known), row)
            if m in old or ds.is_old(c, have[m], snaps_now):
                old.add(m)
                continue
            feed_launch(ctx, c if c.get("migrated") is None or c["migrated"] <= t else dict(c, migrated=None))
            fed[m] = t
            for new, rec in waiting.pop(m, []):
                feed_trades(ctx, c, new, [rec[0]] * len(new))
    return out


def test_fixture_output_unchanged():
    """The lab's dataset is frozen on ~23 Oct: any change to its output must be on purpose (update this hash then)."""
    d, root = fixture()
    out = root / "lab" / "golden.csv.gz"
    build_dataset(root, out, DAY0, NOW, now=NOW)
    assert hashlib.sha256(gzip.open(out, "rb").read()).hexdigest() == FIXTURE_CSV_SHA256


def test_row_for_reproduces_every_batch_row():
    """Given the batch's own inputs, row_for alone gives back every column the batch wrote except the labels."""
    d, root, summary, df, seen = _recorded_build()
    trades, meta = load_trades(root, set(seen))
    snaps = load_snaps(root, set(seen))
    checked = quiet = 0
    for m, (coin, known) in seen.items():
        basis = coin_basis(coin, meta.get(m, {}).get("fetches", []), snaps.get(m, []))
        for moment in (2, 5, 10):
            r = row_for(coin, trades.get(m), snaps.get(m, []), known, moment, basis)
            got = df[(df["mint"] == m) & (df["moment"] == moment)]
            if r is None:
                quiet += 1
                assert got.empty, (m, moment)
                continue
            assert set(r) == set(COLUMNS) - BATCH_ONLY
            for k, v in r.items():
                assert _same(got.iloc[0][k], v), (m[:1], moment, k, got.iloc[0][k], v)
            checked += 1
    assert checked == len(df) and quiet == summary["quiet_skipped"]


def test_live_replay_knows_what_the_lab_knew():
    """Fed live-style (time order, one context per moment), the context gives every coin the same 'known before
    launch' as the batch; the 10-minute row (scored once the 10-minute download landed) equals the lab's row, and
    2-/5-minute rows have the lab's non-trade clues with no trade clues (free mode: no trades yet).
    Old-token skew (documented in feed_trades): coin O only looks old from its download, so live counts its launch
    in the 2-/5-minute contexts; no other fixture coin shares its creator or name, so nothing changes here."""
    d, root, summary, df, seen = _recorded_build()
    coins = [c for c, _ in seen.values()]
    non_trade = [k for k in CLUE_COLUMNS if k not in TRADE_KEYS]
    for moment, delay in ((2, 0), (5, 0), (10, 60)):
        live = _live_replay(root, coins, moment, delay)
        assert set(live) == set(seen)
        compared = 0
        for m, (known, row) in live.items():
            assert known == seen[m][1], (m[:1], moment)
            got = df[(df["mint"] == m) & (df["moment"] == moment)]
            if row is None:
                assert got.empty or got.iloc[0][list(SNAP_KEYS)].isna().all(), (m[:1], moment)
                continue
            lab = got.iloc[0]
            on_time = moment == 10 or row["meta_trades_ok"] == 1          # a download had landed by T (coin G at 5 min)
            keys = [k for k in row if k not in BATCH_ONLY] if on_time else non_trade
            for k in keys:
                assert _same(lab[k], row[k]), (m[:1], moment, k, lab[k], row[k])
            if not on_time:
                assert all(row[k] is None for k in TRADE_KEYS), (m[:1], moment)
            compared += 1
        assert compared >= 14, (moment, compared)


def test_row_for_live_10_minute_download():
    """Free live mode at 10 min: only the 10-minute download exists, and it gives the trade clues the lab used."""
    d, root = fixture()
    first = next(r for p in ds._files(root, "trades") for r in _read(p) if r["mint"] == mint("R") and r["age"] == 10)
    rec = (first["fetched"], first["complete"], first["age"], first["why"])
    snaps = load_snaps(root, {mint("R")})[mint("R")]
    coin = {"mint": mint("R"), "created": DAY0 + 3600, "creator": "CR", "creator_wallet": 1, "sol_amount": 1.0}
    basis = coin_basis(coin, [rec], snaps)
    r10 = row_for(coin, [tuple(x) for x in first["new"]], snaps, {}, 10, basis)
    assert r10["n_trades"] == 3 and r10["meta_trades_ok"] == 1 and r10["meta_weight"] == 1
    assert trade_gate(coin, first["new"], snaps, 10, basis) == (True, True, True)


def test_empty_complete_download_gives_no_trade_clues():
    """A busy coin whose 'complete' download had no trades (pump.fun answered an empty list before the 16 Oct
    strict-pages fix) is broken data: no trade clues, counted as incomplete -- never zeros the lab would trust."""
    d, root = fixture()
    c = DAY0 + 3600 + 960
    s = Store(root)
    s.add_coin({"mint": mint("E"), "name": "name E", "symbol": "E", "sol_amount": 1.0, "created": c, "creator": "CE",
                "trades_saved": 1, "peak_m5": 60, "trade_fetches": 1})
    s.close()
    gz(root / "trades" / f"{day(c)}.jsonl.gz", [fetch(mint("E"), c, [])])
    gz(root / "snapshots" / f"{day(c)}.jsonl.gz", [snap_row(mint("E"), c, 60)])
    out = root / "lab" / "empty.csv.gz"
    summary = build_dataset(root, out, DAY0, NOW, now=NOW)
    df = pd.read_csv(out)
    for m in (2, 5, 10):
        r = df[(df["mint"] == mint("E")) & (df["moment"] == m)].iloc[0]
        assert pd.isna(r["n_trades"]) and pd.isna(r["snipers_2s"]) and r["meta_trades_ok"] == 0, m
    assert summary["coins_trades_incomplete"] == 3                     # C, G and now E


def test_row_for_live_before_any_download():
    """At 2 or 5 min free live mode has no trades: the row keeps its snapshot clues and has no trade clues."""
    d, root = fixture()
    snaps = load_snaps(root, {mint("R")})[mint("R")]
    coin = {"mint": mint("R"), "created": DAY0 + 3600, "creator": "CR", "creator_wallet": None, "sol_amount": 1.0}
    basis = coin_basis(coin, [], snaps)
    r2 = row_for(coin, None, snaps, {}, 2, basis)
    assert all(r2[k] is None for k in TRADE_KEYS) and r2["m5_txns"] == 41 and r2["busy_by_t"] == 1
    assert r2["meta_trades_ok"] is None                                         # no download: not in the trade group
    assert r2["meta_weight"] == 0      # "due a download but none" -- lab-only meta: live must never filter on it
    assert row_for(coin, None, [], {}, 2, basis) is None                         # nothing seen by T: no row at all
    assert row_for(coin, None, None, {}, 2, coin_basis(coin, [], None)) is None


def test_creator_without_a_wallet_id_never_traded():
    """Coin X's creator never appears in any saved trade: 'creator sold' is 0 (it never traded), not missing -- the
    same answer whether or not that wallet trades somewhere later, so live and the lab agree."""
    d, summary, df, row = built()
    assert row("X", 2)["creator_sold"] == 0 and pd.isna(row("X", 2)["creator_sold_share"])
    assert creator_wallet_id("CX", {}.get) == NO_WALLET_ID and creator_wallet_id("CR", {"CR": 4}.get) == 4
    assert creator_wallet_id(None, {}.get) is None


def test_row_for_needs_the_creator_wallet():
    """Without creator_wallet the creator's own launch buy would count as a sniper: refuse instead of guessing."""
    coin = {"mint": mint("R"), "created": DAY0 + 3600, "creator": "CR"}
    try:
        row_for(coin, None, [], {}, 2, coin_basis(coin, [], []))
    except KeyError:
        pass
    else:
        raise AssertionError("row_for accepted a coin without creator_wallet")
    try:
        feed_runner(Context(), coin, [tr(DAY0 + 3600, 0, 1)])
    except KeyError:
        pass
    else:
        raise AssertionError("feed_runner accepted a coin without creator_wallet")


def test_row_for_with_a_live_trade_stream():
    """A future live stream sees every coin from launch: weight=1 and one 'download' at the scoring time."""
    d, root = fixture()
    trades, _ = load_trades(root, {mint("R")})
    snaps = load_snaps(root, {mint("R")})[mint("R")]
    created = DAY0 + 3600
    coin = {"mint": mint("R"), "created": created, "creator": "CR", "creator_wallet": 1, "sol_amount": 1.0}
    basis = coin_basis(coin, [(created + 125, True, None, "stream")], snaps, weight=1)
    r2 = row_for(coin, trades[mint("R")], snaps, {}, 2, basis)
    assert r2["n_trades"] == 2 and r2["meta_trades_ok"] == 1 and r2["meta_weight"] == 1   # only trades by 2 min
    assert coin_basis(coin, [], snaps, v2_from=NOW, weight=1)[1] == 0                      # old era: still none


def test_feed_runner_proves_early_buyers_after_the_grade():
    created = DAY0 + 3600
    coin = {"mint": mint("R"), "created": created, "creator": "CR", "creator_wallet": 1}
    trades = [tr(created, 0, 1), tr(created, 30, 2), tr(created, 599, 3), tr(created, 700, 4), tr(created, 40, 5, "s")]
    ctx = Context()
    assert feed_runner(ctx, coin, trades, grade_time=created + 90000)
    assert ctx.at({"mint": "x", "created": created + 89999})["proven_wallets"] == set()
    assert ctx.at({"mint": "y", "created": created + 90000})["proven_wallets"] == {2, 3}   # not the creator, a seller,
    late = Context()                                                                          # or a buyer after 10 min
    feed_runner(late, coin, trades)                                                           # grade time unknown
    assert late.at({"mint": "z", "created": created + GRADE_GIVE_UP_H * 3600})["proven_wallets"] == {2, 3}
    old = [tr(created, -1200, 7)] + trades                                                    # traded before "launch"
    assert not feed_runner(Context(), coin, old)


def test_feeding_helpers():
    ctx = Context()
    coin = {"mint": "g", "created": 1000.0, "creator": "C1", "migrated": 1500.0, "instant": 0, "name": "Gee"}
    feed_launch(ctx, coin)
    feed_launch(ctx, {"mint": "i", "created": 1100.0, "creator": "C2", "migrated": 1100.2, "instant": 1})
    assert ctx.at({"mint": "a", "created": 1499.0, "creator": "C1"})["creator_graduated"] == 0
    k = ctx.at({"mint": "b", "created": 1600.0, "creator": "C1", "name": "gee!"})
    assert k["creator_graduated"] == 1 and k["creator_launches"] == 1 and k["same_name_1h"] == 1
    assert ctx.at({"mint": "c", "created": 1700.0, "creator": "C2"})["creator_graduated"] == 0   # instant: not counted
    assert is_runner({2: {"runner": 1, "audit": 0}}) and not is_runner({2: {"runner": 1, "audit": 1}, 5: {"runner": 0, "audit": 0}})


if __name__ == "__main__": run(globals())


