"""Live launch feeds: every new pump.fun coin + every graduation, from PumpPortal's free websocket and (owner 26 Oct)
PumpDev's, which sends the launches PumpPortal's free stream leaves out."""
import json
import threading
import time

from websockets.sync.client import connect

from tracker.config import (GRADE1M_AGE_H, GRADE1M_DEADLINE_H, GRADE5M_AGE_H, INSTANT_SOL, PUMPDEV_WS, SNAPSHOT_AGES_MIN,
                            SOL_MINT, TRADE_AGES_MIN, TRADE_DEADLINE_S, TRADE_DELAY_S, WS_URL)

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


def pumpdev_to_portal(d):
    """One PumpDev message -> the same message in PumpPortal's shape (for parse_event), or None.

    PumpDev sends quoteMint / quoteAmount / marketCapQuote instead of solAmount / marketCapSol. Only a SOL-quoted coin
    has its amounts in SOL; other quotes (PUMP, xStocks, ...) leave them empty, so a non-SOL amount can't mark a coin
    instant. create_pool on pumpswap is pump.fun's graduation, PumpPortal's 'migrate'."""
    if not isinstance(d, dict):
        return None
    d = d["data"] if isinstance(d.get("data"), dict) else d
    kind, mint = d.get("txType"), d.get("mint")
    if not isinstance(mint, str) or not mint:
        return None
    if kind == "create":
        sol = d.get("quoteMint") in (None, SOL_MINT)
        return {"txType": "create", "mint": mint, "traderPublicKey": d.get("traderPublicKey"), "name": d.get("name"),
                "symbol": d.get("symbol"), "uri": d.get("uri"), "initialBuy": d.get("initialBuy"),
                "solAmount": d.get("quoteAmount") if sol else None,
                "marketCapSol": d.get("marketCapQuote") if sol else None, "signature": d.get("signature")}
    if kind == "create_pool" and d.get("source") in (None, "pumpswap"):
        return {"txType": "migrate", "mint": mint, "pool": d.get("pool"), "signature": d.get("signature")}
    return None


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
    URL, SUBSCRIBE, SOURCE, KINDS = WS_URL, ("subscribeNewToken", "subscribeMigration"), None, ALL_KINDS

    def __init__(self, store, log=print, name="feed"):
        super().__init__(daemon=True, name=name)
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
        if self.SOURCE and kind in ("create", "migrate"):
            row["source"] = self.SOURCE                  # which feed brought it (coins.source; 'live' = PumpPortal)
        if kind == "create":
            self.store.append("events", {**row, "ev": "create"}, now)
            if self.store.add_coin(row):
                schedule_coin(self.store, row, self.KINDS)
                self.stats["created"] += 1
            elif self.SOURCE is None and self.store.adopt(row["mint"]):
                # PumpDev had it first (snapshots only): PumpPortal sends it too, so it gets everything else now,
                # timed from when it was first seen -- exactly as if PumpPortal alone had sent it
                coin = self.store.coin(row["mint"])
                schedule_coin(self.store, coin, tuple(k for k in ALL_KINDS if k not in PumpDevFeed.KINDS))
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
                with connect(self.URL, max_size=2 ** 22, open_timeout=20) as ws:
                    for method in self.SUBSCRIBE:
                        ws.send(json.dumps({"method": method}))
                    self.on_connected(time.time())
                    backoff = 2
                    self.log(f"{self.name} connected")
                    while not self.stop.is_set():
                        raw = ws.recv(timeout=180)       # no launch for 3 minutes = something is wrong
                        self.handle(json.loads(raw), time.time())
            except Exception as e:  # noqa: BLE001 -- keep recording whatever happens
                self.stats["reconnects"] += 1
                self.log(f"{self.name} error {type(e).__name__}: {str(e)[:200]} -- reconnect in {backoff}s")
                self.stop.wait(backoff)
                backoff = min(backoff * 2, 120)


class PumpDevFeed(Feed):
    """The second launch feed: the same storage and scheduling as Feed, from PumpDev's socket. A coin both feeds send
    is stored once (whichever arrives first sets `created`); 'dup' counts the ones PumpPortal had already sent."""
    URL, SUBSCRIBE, SOURCE, KINDS = PUMPDEV_WS, ("subscribeNewToken",), "pumpdev", ("dex",)

    def __init__(self, store, log=print):
        super().__init__(store, log=log, name="pumpdev")
        self.stats = {"created": 0, "dup": 0, "migrated": 0, "reconnects": 0}

    def handle(self, d, now):
        self.last_msg = now
        p = pumpdev_to_portal(d)
        if p is None:
            return
        n = self.stats["created"]
        super().handle(p, now)
        if p["txType"] == "create" and self.stats["created"] == n:
            self.stats["dup"] += 1
