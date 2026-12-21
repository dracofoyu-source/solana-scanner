"""One-time import of the overnight spike's data (spike/recorder.py, data/{events,dex,trades}) into the tracker.

Run only while the tracker is stopped:  python -m tracker.importer <spike data dir>
Re-running is safe: each file remembers how many lines were imported (meta key "imported_spike_files").
Coins the live tracker already recorded keep their own data; spike snapshots/trades are added only for spike coins.
"""
import gzip
import json
import sys
import time
from pathlib import Path

from tracker.config import GRADE1M_DEADLINE_H, INSTANT_SOL
from tracker.feed import schedule_coin
from tracker.snapshots import apply_snapshot
from tracker.trades import program_code

META_KEY = "imported_spike_files"


def _lines(path, skip):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for i, line in enumerate(f):
            if i >= skip:
                yield i, json.loads(line)


def import_spike(store, spike_data_dir, now):
    spike = Path(spike_data_dir)
    done = json.loads(store.meta_get(META_KEY, "{}"))
    got = {"coins": 0, "migrations": 0, "snapshots": 0, "trade_rows": 0}

    def rows(kind):
        for path in sorted((spike / kind).glob("*.jsonl.gz")):
            key = f"{kind}/{path.name}"
            for i, row in _lines(path, done.get(key, 0)):
                done[key] = i + 1
                yield row

    spike_coins = set()
    for r in rows("events"):
        if r.get("ev") == "create" and r.get("mint"):
            coin = {"mint": r["mint"], "created": r["ts"], "creator": r.get("traderPublicKey"), "name": r.get("name"),
                    "symbol": r.get("symbol"), "uri": r.get("uri"), "initial_buy": r.get("initialBuy"),
                    "sol_amount": r.get("solAmount"), "mc_sol": r.get("marketCapSol"),
                    "instant": 1 if (r.get("solAmount") or 0) >= INSTANT_SOL else 0, "source": "spike"}
            if store.add_coin(coin):
                got["coins"] += 1
                kinds = ("grade1m", "grade5m") if now < coin["created"] + GRADE1M_DEADLINE_H * 3600 else ("grade5m",)
                schedule_coin(store, coin, kinds=kinds)
        elif r.get("ev") == "migrate" and r.get("mint"):
            store.mark_migrated(r["mint"], r["ts"])
            got["migrations"] += 1
    with store.lock:
        spike_coins = {m for (m,) in store.db.execute("SELECT mint FROM coins WHERE source='spike'")}

    seen = set()
    for r in rows("dex"):
        key = (r["mint"], r["cp"])
        if r["mint"] not in spike_coins or key in seen:      # restart duplicates: keep the first snapshot
            continue
        seen.add(key)
        store.append("snapshots", {"mint": r["mint"], "age": r["cp"], "ts": r["ts"], "pairs": r["pairs"], "src": "spike"},
                     r["ts"])
        apply_snapshot(store, r["mint"], r["cp"], r["pairs"], r["ts"])
        got["snapshots"] += 1

    for r in rows("trades"):
        if r["mint"] not in spike_coins:
            continue
        trades = list(reversed(r["trades"]))                  # spike saved newest first
        ids = store.wallet_ids([t[1] or "" for t in trades])
        new = [[int(t[0]), wid, t[2], float(t[3] or 0), float(t[4] or 0), float(t[5] or 0), program_code(t[6]), None]
               for t, wid in zip(trades, ids)]
        store.append("trades", {"mint": r["mint"], "age": 60, "fetched": r["fetched"], "pages": r["pages"],
                                "complete": r["complete"], "new": new, "src": "spike"}, r["fetched"])
        c = store.coin(r["mint"])
        store.update_coin(r["mint"], trade_fetches=(c["trade_fetches"] or 0) + 1,
                          trades_saved=(c["trades_saved"] or 0) + len(new))
        got["trade_rows"] += 1

    store.meta_set(META_KEY, json.dumps(done))
    store.flush()
    return got


if __name__ == "__main__":
    from tracker.config import DATA_DIR
    from tracker.store import Store

    if len(sys.argv) != 2:
        sys.exit("usage: python -m tracker.importer <spike data dir>")
    st = Store(DATA_DIR)
    print(import_spike(st, Path(sys.argv[1]), time.time()))
    st.close()
