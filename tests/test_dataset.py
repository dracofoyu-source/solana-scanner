import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import gzip
import json
import tempfile
from datetime import datetime, timezone
import pandas as pd
from tests._t import run
from tracker.dataset import build_dataset, load_snaps, load_trades
from tracker.features import clues
from tracker.store import Store

DAY0 = datetime(2026, 10, 14, tzinfo=timezone.utc).timestamp()
NOW = DAY0 + 3 * 86400


def mint(tag):
    return (tag + "1" * 44)[:44]


def day(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")


def gz(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "at", encoding="utf-8") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows)


def tr(created, sec, wallet, side="b", sol=1.0, tokens=100.0):
    return [int(created + sec), wallet, side, sol, tokens, 1e-8 * (1 + sec / 100), "c", int((sec + 5) * 1000)]


def snap_row(m, created, sec, m5=40):
    return {"mint": m, "age": sec // 60, "ts": created + sec, "pairs": [{"dex": "pumpfun", "mc": 9000, "fdv": 9000,
            "tx": {"m5": {"buys": m5, "sells": 1}}, "vol": {"h1": 500}, "chg": {"m5": 3}, "web": 0, "soc": [], "boost": None}]}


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
        "F": dict(created=t0 + 180, creator="CF", peak_m5=40),
        "I": dict(created=t0 + 240, creator="CI", instant=1, migrated=t0 + 240.2, peak_m5=0),
        "X": dict(created=t0 + 300, creator="CX", trades_saved=3, graded=2, peak_m5=60, trade_fetches=1),
        "P": dict(created=NOW - 3600, creator="CP", trades_saved=3, peak_m5=60, trade_fetches=1),
        "O": dict(created=t0 + 360, creator="CO", trades_saved=3, peak_m5=60, trade_fetches=1),   # old token, seen as new
        "U": dict(created=t0 + 420, creator="CU", peak_m5=60),                                     # old pair on DexScreener
    }
    for tag, c in coins.items():
        s.add_coin({"mint": mint(tag), "name": f"name {tag}", "symbol": tag, "sol_amount": 1.0, **c})
    s.put_grade(mint("R"), 2, grade(1)); s.put_grade(mint("R"), 5, grade(1))
    s.put_grade(mint("N"), 2, grade(0)); s.put_grade(mint("N"), 5, grade(0))
    ids = s.wallet_ids(["CR", "w1", "w2"])
    s.close()
    cr = coins["R"]["created"]
    # R's trades arrive in two fetches that overlap by one trade (10-min grab + 60-min top-up)
    gz(root / "trades" / f"{day(cr)}.jsonl.gz", [
        {"mint": mint("R"), "age": 10, "fetched": cr + 640, "complete": True, "why": "busy",
         "new": [tr(cr, -1, ids[0]), tr(cr, 20, ids[1]), tr(cr, 200, ids[2])]},
        {"mint": mint("R"), "age": 60, "fetched": cr + 3640, "complete": True, "why": "busy",
         "new": [tr(cr, 200, ids[2]), tr(cr, 900, ids[1], "s")]}])
    for tag in ("N", "X", "P"):
        c = coins[tag]["created"]
        gz(root / "trades" / f"{day(c)}.jsonl.gz", [{"mint": mint(tag), "age": 10, "fetched": c + 640, "complete": True,
                                                     "why": "busy", "new": [tr(c, -1, ids[0] if tag == "N" else 99), tr(c, 30, 5)]}])
    c = coins["O"]["created"]                                          # traded 20 min before the "launch" we saw
    gz(root / "trades" / f"{day(c)}.jsonl.gz", [{"mint": mint("O"), "age": 10, "fetched": c + 640, "complete": True,
                                                 "why": "busy", "new": [tr(c, -1200, 7), tr(c, 30, 5)]}])
    for tag, c in coins.items():
        row = snap_row(mint(tag), c["created"], 60, m5=2 if tag == "Q" else 40)
        row["pairs"][0]["pc"] = (c["created"] - (400 * 86400 if tag == "U" else 0.5)) * 1000
        gz(root / "snapshots" / f"{day(c['created'])}.jsonl.gz", [row])
    return d, root


def test_trades_merged_once():
    d, root = fixture()
    trades, meta = load_trades(root, {mint("R")})
    assert len(trades[mint("R")]) == 4                                 # 5 rows saved, one overlap
    assert [x[0] for x in trades[mint("R")]] == sorted(x[0] for x in trades[mint("R")])
    assert meta[mint("R")] == {"complete": True, "why": ["busy"]}


def test_labels_and_rows():
    d, root = fixture()
    out = root / "lab" / "ds.csv.gz"
    summary = build_dataset(root, out, DAY0, NOW, now=NOW)
    df = pd.read_csv(out)
    lab = {(r["mint"][:1], r["moment"]): (r["label_status"], r["runner"]) for _, r in df.iterrows()}
    assert lab[("R", 2)] == ("graded", 1) and lab[("N", 2)] == ("graded", 0)
    assert lab[("Q", 2)][0] == "assumed_no" and lab[("Q", 2)][1] == 0
    assert lab[("F", 2)][0] == "unlabeled"                             # early fake never fetched or graded
    assert lab[("I", 2)][0] == "instant" and lab[("X", 2)][0] == "incomplete" and lab[("P", 2)][0] == "pending"
    assert summary["rows"] == len(df) and summary["labels"]["graded"] == len(df[df.label_status == "graded"])
    assert set(df["moment"]) == {2, 5, 10}
    r2 = df[(df["mint"] == mint("R")) & (df["moment"] == 2)].iloc[0]
    assert r2["n_trades"] == 2 and r2["has_trades"] == 1 and r2["why"] == "busy"


def test_old_tokens_marked_not_new():
    d, root = fixture()
    out = root / "lab" / "ds.csv.gz"
    summary = build_dataset(root, out, DAY0, NOW, now=NOW)
    df = pd.read_csv(out)
    status = {r["mint"][:1]: r["label_status"] for _, r in df[df.moment == 2].iterrows()}
    assert status["O"] == "not_new"                                    # first trade 20 min before the launch
    assert status["U"] == "not_new"                                    # its DexScreener pair is 400 days old
    assert status["R"] == "graded" and status["Q"] == "assumed_no"     # a pair made 0.5 s early is normal
    assert summary["labels"]["not_new"] == len(df[df.label_status == "not_new"])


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
    assert set(pairs[1]) == {"dex", "mc", "fdv", "liq", "pc", "tx", "vol", "chg", "soc", "web", "boost"}
    assert pairs[1]["tx"] == {"m5": {"buys": 30, "sells": 9}} and pairs[1]["vol"] == {"h1": 2000} and len(pairs) == 2
    coin = {"mint": mint("S"), "created": created}
    assert clues(coin, None, snaps[mint("S")], {}, 2) == clues(coin, None, [row], {}, 2)


def test_context_fed_in_launch_order():
    d, root = fixture()
    out = root / "lab" / "ds.csv.gz"
    build_dataset(root, out, DAY0, NOW, now=NOW)
    df = pd.read_csv(out)
    n2 = df[(df["mint"] == mint("N")) & (df["moment"] == 2)].iloc[0]
    assert n2["creator_launches"] == 1                                 # R came first from the same creator
    assert n2["proven_buyers"] == 0                                    # R's grade wasn't known yet (25.5 h rule)


if __name__ == "__main__": run(globals())
