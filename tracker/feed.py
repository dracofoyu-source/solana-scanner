"""Live launch feed: every new pump.fun coin + every graduation, from PumpPortal's free websocket."""
import json
import threading
import time

from websockets.sync.client import connect

from tracker.config import (GRADE1M_AGE_H, GRADE1M_DEADLINE_H, GRADE5M_AGE_H, INSTANT_SOL, SNAPSHOT_AGES_MIN,
                            TRADE_AGES_MIN, TRADE_DEADLINE_S, TRADE_DELAY_S, WS_URL)

ALL_KINDS = ("dex", "trades", "grade1m", "grade5m")
FEED_GAP_S = 60            # silence longer than this before a (re)connect is recorded as a gap


def parse_event(d, now):
    if d.get("txType") == "create" and d.get("mint"):
        sol = d.get("solAmount") or 0
        return "create", {"mint": d["mint"], "created": now, "creator": d.get("traderPublicKey"),
                          "name": d.get("name"), "symbol": d.get("symbol"), "uri": d.get("uri"),
                          "initial_buy": d.get("initialBuy"), "sol_amount": d.get("solAmount"),
                          "mc_sol": d.get("marketCapSol"), "instant": 1 if sol >= INSTANT_SOL else 0,
                          "signature": d.get("signature"), "pool": d.get("pool")}
    if d.get("txType") == "migrate" and d.get("mint"):
        return "migrate", {"mint": d["mint"], "ts": now, "pool": d.get("pool"), "signature": d.get("signature")}
    if set(d) == {"message"}:
        return None
    return "other", d


def schedule_coin(store, coin, kinds=ALL_KINDS):
    created, mint = coin["created"], coin["mint"]
    if "dex" in kinds:
        for a in SNAPSHOT_AGES_MIN:
            store.schedule(mint, "dex", a, created + 60 * a)
    if "trades" in kinds:
        for a in TRADE_AGES_MIN:
            due = created + 60 * a + TRADE_DELAY_S
            store.schedule(mint, "trades", a, due, due + TRADE_DEADLINE_S[a])
    if "grade1m" in kinds:
        store.schedule(mint, "grade1m", GRADE1M_AGE_H * 60, created + GRADE1M_AGE_H * 3600,
                       created + GRADE1M_DEADLINE_H * 3600)
    if "grade5m" in kinds:
        store.schedule(mint, "grade5m", GRADE5M_AGE_H * 60, created + GRADE5M_AGE_H * 3600)


class Feed(threading.Thread):
    def __init__(self, store, log=print):
        super().__init__(daemon=True, name="feed")
        self.store, self.log = store, log
        self.stats = {"created": 0, "migrated": 0, "reconnects": 0}
        self.stop = threading.Event()
        self.last_msg = None

    def on_connected(self, now):
        """Measured from the last message received, so PC sleep and stalls count from when they began."""
        if self.last_msg is not None and now - self.last_msg > FEED_GAP_S:
            self.store.add_gap(self.last_msg, now, "feed")
        self.last_msg = now

    def handle(self, d, now):
        self.last_msg = now
        ev = parse_event(d, now)
        if ev is None:
            return
        kind, row = ev
        if kind == "create":
            self.store.append("events", {**row, "ev": "create"}, now)
            if self.store.add_coin(row):
                schedule_coin(self.store, row)
                self.stats["created"] += 1
        elif kind == "migrate":
            self.store.append("events", {**row, "ev": "migrate"}, now)
            self.store.mark_migrated(row["mint"], now)
            self.stats["migrated"] += 1
        else:
            self.store.append("events", {**row, "ev": "other", "ts": now}, now)

    def run(self):
        backoff = 2
        while not self.stop.is_set():
            try:
                with connect(WS_URL, max_size=2 ** 22, open_timeout=20) as ws:
                    ws.send(json.dumps({"method": "subscribeNewToken"}))
                    ws.send(json.dumps({"method": "subscribeMigration"}))
                    self.on_connected(time.time())
                    backoff = 2
                    self.log("feed connected")
                    while not self.stop.is_set():
                        raw = ws.recv(timeout=180)       # no launch for 3 minutes = something is wrong
                        self.handle(json.loads(raw), time.time())
            except Exception as e:  # noqa: BLE001 -- keep recording whatever happens
                self.stats["reconnects"] += 1
                self.log(f"feed error {type(e).__name__}: {str(e)[:200]} -- reconnect in {backoff}s")
                self.stop.wait(backoff)
                backoff = min(backoff * 2, 120)
