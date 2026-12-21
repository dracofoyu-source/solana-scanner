"""DexScreener snapshots of every coin at fixed ages, batched up to 30 coins a request."""
import threading
import time

from tracker.config import BATCH_WAIT_S, DEAD_AT_MIN, DEAD_H1_TXNS, DEX_URL, SNAPSHOT_AGES_MIN, TRADE_AGES_MIN

RETRY_WINDOW_S = 600       # a failed snapshot is retried while it's less than 10 minutes late, then dropped
STALE_MIN_S, STALE_FRAC = 600, 0.5   # a snapshot later than max(10 min, half the coin's age) is meaningless: drop
# Owner 20 Oct: the 10-minute trade download decides on this snapshot (m5_at10 / peak_at10), so a late job doesn't read
# the 15-minute one (in 43 h, 65 coins busy at 10 min were skipped that way and lost to the lab).
FIRST_GATE_AGE = max(a for a in SNAPSHOT_AGES_MIN if a <= TRADE_AGES_MIN[0])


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


def pick_batch(n_due, oldest_due, now):
    return n_due >= 30 or (oldest_due is not None and now - oldest_due >= BATCH_WAIT_S)


def _txns(pairs, window):
    return sum(((p.get("tx") or {}).get(window) or {}).get(k) or 0 for p in pairs for k in ("buys", "sells"))


def apply_snapshot(store, mint, age_min, pairs, now):
    coin = store.coin(mint)
    if coin is None:
        return
    fields = {"last_m5": _txns(pairs, "m5"), "last_h1": _txns(pairs, "h1"), "last_snap": now}
    fields["peak_m5"] = max(coin.get("peak_m5") or 0, fields["last_m5"])      # busiest 5 minutes seen so far
    fields["snaps"] = (coin.get("snaps") or 0) + 1         # durable: checkpoint rows are pruned after 2 days
    if age_min == FIRST_GATE_AGE:
        fields["m5_at10"], fields["peak_at10"] = fields["last_m5"], fields["peak_m5"]
    mc = max(((p.get("mc") or p.get("fdv") or 0) for p in pairs), default=0)
    if mc:
        lo = coin["snap_lo_mc"]
        if lo and mc >= 2 * lo:
            fields["x2_seen"] = 1
        fields["snap_lo_mc"] = mc if lo is None else min(lo, mc)
    for p in pairs:
        if p.get("pair"):
            store.add_pair(p["pair"], mint, p.get("dex"))
    if age_min == DEAD_AT_MIN and fields["last_h1"] < DEAD_H1_TXNS:
        fields["dead"] = 1
        store.skip_rest(mint, "dex", age_min)
    store.update_coin(mint, **fields)


class Snapshotter(threading.Thread):
    def __init__(self, store, http, log=print):
        super().__init__(daemon=True, name="snapshots")
        self.store, self.http, self.log = store, http, log
        self.stats = {"calls": 0, "rows": 0, "failed_calls": 0, "dropped": 0, "stale": 0}
        self.stop = threading.Event()

    def step(self, now):
        """One batch if one is ready. Returns None (nothing to do), True (ok) or False (request failed)."""
        self.stats["stale"] += self.store.drop_stale("dex", now, STALE_MIN_S, STALE_FRAC)
        n, oldest = self.store.peek_due("dex", now)
        if not pick_batch(n, oldest, now):
            return None
        # after a sleep: newest first, so coins that are young right now get their snapshots on time
        taken = self.store.take_due("dex", now, 30, newest_first=n > 30)
        best = {}
        for r in taken:                                   # one snapshot per coin per batch: its latest age
            if r["mint"] not in best or r["age_min"] > best[r["mint"]]["age_min"]:
                best[r["mint"]] = r
        for r in taken:
            if r is not best[r["mint"]]:
                self.store.finish(r["mint"], "dex", r["age_min"], 3)
        rows = list(best.values())
        mints = [r["mint"] for r in rows]
        status, data = self.http.get_json(DEX_URL + ",".join(mints))
        self.stats["calls"] += 1
        if status == 200 and isinstance(data, list):
            by_mint = {}
            for p in data:
                m = (p.get("baseToken") or {}).get("address")
                if m:
                    by_mint.setdefault(m, []).append(compact_pair(p))
            for r in rows:
                pairs = by_mint.get(r["mint"], [])
                self.store.append("snapshots", {"mint": r["mint"], "age": r["age_min"], "ts": now, "pairs": pairs}, now)
                apply_snapshot(self.store, r["mint"], r["age_min"], pairs, now)
                self.store.finish(r["mint"], "dex", r["age_min"], 2)
            self.stats["rows"] += len(rows)
            return True
        self.stats["failed_calls"] += 1
        for r in rows:
            late = now - r["due"] >= RETRY_WINDOW_S
            self.store.finish(r["mint"], "dex", r["age_min"], 4 if late else 0)
            self.stats["dropped"] += late
        return False

    def run(self):
        while not self.stop.is_set():
            try:
                ok = self.step(time.time())
            except Exception as e:  # noqa: BLE001
                self.log(f"snapshots error {type(e).__name__}: {str(e)[:200]}")
                ok = False
            self.stop.wait(30 if ok is False else 1)
