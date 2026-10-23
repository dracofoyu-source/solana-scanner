"""The paper trader's brain (RULES.md sections 1-4). step() does at most one Jupiter quote: a due buy first, then a due
sale, then the open trade checked longest ago. Everything else (late posts, time limits, dead coins, the verdict) is
decided without a quote. Amounts are lamports; dollars only in status(), at the starting SOL price."""
import time

from callpaper.config import (BUY_DEADLINE_S, BUY_DELAY_S, CHECK_EVERY_S, FEE_LAMPORTS, FILL_DELAY_S, JUDGE_AFTER,
                              LAMPORTS, LINE, NO_ROUTE_S, RETRY_S, RULES, START_USD, TRADE_USD)
from callpaper.rules import price_reason, time_reason

RUNNING = "running"


class Book:
    def __init__(self, start):
        self.start, self.cash, self.closed = start, start, 0


class Engine:
    def __init__(self, store, quotes, clock=time.time, log=print, sleep=time.sleep):
        self.store, self.quotes, self.clock, self.log, self.sleep = store, quotes, clock, log, sleep
        self.pending_buys, self.seen, self.by_id, self.books = {}, set(), {}, {}
        self.last_balance_log = 0.0

    # ------------------------------------------------------------ start / restart

    def start(self):
        meta = self.store.meta()
        if "sol_usd" not in meta:
            sol = None
            while sol is None:
                sol = self.quotes.sol_usd() if self.quotes.ready() else None
                if sol is None:
                    self.sleep(2)
            meta = {"started_at": self.clock(), "sol_usd": sol, "size": round(TRADE_USD / sol * LAMPORTS),
                    "start_lamports": round(START_USD / sol * LAMPORTS), "verdict": RUNNING, "verdict_at": None}
            meta["min_a"] = meta["start_lamports"]
            self.store.set_meta(**meta)
            self.log(f"callpaper: new test, SOL ${sol:.2f}, ${TRADE_USD:.0f} = {meta['size']} lamports per callout")
        self.started_at, self.sol_usd = meta["started_at"], meta["sol_usd"]
        self.size, self.start_lamports = meta["size"], meta["start_lamports"]
        self.status_word, self.verdict_at, self.min_a = meta["verdict"], meta["verdict_at"], meta["min_a"]
        trades = self.store.trades()
        self.by_id = {t["id"]: t for t in trades}
        self.seen = {t["message_id"] for t in trades} | self.store.miss_ids()
        for rule in RULES:
            b = Book(self.start_lamports)
            for t in trades:
                b.cash -= t["cost"]
                if rule in t["exits"]:
                    b.cash += t["exits"][rule][1]
                    b.closed += 1
            self.books[rule] = b

    # ------------------------------------------------------------ reading

    def trades(self):
        return list(self.by_id.values())

    def trade(self, tid):
        return self.by_id[tid]

    def open_trades(self):
        return [t for t in self.by_id.values() if t["open"]]

    def balance(self, rule):
        return self.books[rule].cash + sum(t["cost"] if t["last_value"] is None else t["last_value"]
                                           for t in self.by_id.values() if rule in t["open"])

    def verdict(self):
        return self.status_word, self.verdict_at

    def usd(self, lamports):
        return lamports / LAMPORTS * self.sol_usd

    def status(self):
        rules = {}
        for r in RULES:
            done = [t for t in self.by_id.values() if r in t["exits"]]
            rules[r] = {"balance_usd": round(self.usd(self.balance(r)), 2),
                        "profit_usd": round(self.usd(self.balance(r) - self.start_lamports), 2),
                        "closed": len(done), "open": sum(1 for t in self.by_id.values() if r in t["open"]),
                        "wins": sum(1 for t in done if t["exits"][r][1] > t["cost"])}
        return {"paper_only": True, "verdict": self.status_word, "verdict_at": self.verdict_at,
                "started_at": self.started_at, "sol_usd": self.sol_usd, "size_usd": round(self.usd(self.size), 2),
                "line_usd": round(self.usd(LINE * self.start_lamports), 2),
                "lowest_a_usd": round(self.usd(self.min_a), 2), "judge_after": JUDGE_AFTER, "rules": rules,
                "missed": dict(self.store.misses()), "updated_at": self.clock()}

    # ------------------------------------------------------------ posts in

    def offer_posts(self, posts):
        now = self.clock()
        for p in posts:
            if p["message_id"] in self.seen:
                continue
            self.seen.add(p["message_id"])
            if self.status_word != RUNNING:
                self._miss(p, "test over", now)
            elif now > p["posted"] + BUY_DEADLINE_S:
                self._miss(p, "seen too late", now)
            else:
                self.pending_buys[p["message_id"]] = {**p, "tries": 0, "last_try": None}

    def _miss(self, p, reason, now):
        self.store.add_miss(p, reason, now)
        self.log(f"callpaper: missed {p['mint']}: {reason}")

    # ------------------------------------------------------------ one step

    def step(self):
        now = self.clock()
        self._sweep(now)
        if not self.quotes.ready():
            return False
        job = self._next_job(now)
        if job is None:
            return False
        kind, x = job
        {"buy": self._buy, "fill": self._fill, "check": self._check}[kind](x, now)
        return True

    def _sweep(self, now):
        for mid, p in list(self.pending_buys.items()):
            if self.status_word != RUNNING:
                del self.pending_buys[mid]
                self._miss(p, "test over", now)
            elif now > p["posted"] + BUY_DEADLINE_S:
                del self.pending_buys[mid]
                self._miss(p, "no quote within 60 s" if p["tries"] else "no quote budget within 60 s", now)
        changed = False
        for t in self.open_trades():
            if now - t["last_ok"] >= NO_ROUTE_S:
                for rule in list(t["open"]):
                    self._close(t, rule, "no route 30 min", 0, now)
                self.store.save_trade(t)
                changed = True
                continue
            for rule in t["open"]:
                why = None if rule in t["pending"] else time_reason(rule, now - t["bought_at"])
                if why:
                    t["pending"][rule] = [why, now]
                    self.store.save_trade(t)
        if changed:
            self._after_change(now)

    def _next_job(self, now):
        open_mints = {t["mint"] for t in self.open_trades()}
        for p in sorted(self.pending_buys.values(), key=lambda x: x["posted"]):
            if now < p["posted"] + BUY_DELAY_S or (p["last_try"] is not None and now < p["last_try"] + RETRY_S):
                continue
            if p["mint"] in open_mints:
                del self.pending_buys[p["message_id"]]
                self._miss(p, "already open", now)
                continue
            if self.books["A"].cash < self.size + FEE_LAMPORTS:
                del self.pending_buys[p["message_id"]]
                self._miss(p, "no cash", now)
                continue
            return "buy", p
        opens = self.open_trades()
        fills = [t for t in opens if any(now >= trig + FILL_DELAY_S for _, trig in t["pending"].values())
                 and (t.get("last_fill_try") is None or now >= t["last_fill_try"] + RETRY_S)]
        if fills:
            return "fill", min(fills, key=lambda t: min(trig for _, trig in t["pending"].values()))
        checks = [t for t in opens if now >= t["last_check"] + CHECK_EVERY_S
                  and any(r not in t["pending"] for r in t["open"])]
        if checks:
            return "check", min(checks, key=lambda t: t["last_check"])
        return None

    # ------------------------------------------------------------ the three jobs

    def _buy(self, p, now):
        tokens = self.quotes.buy(p["mint"], self.size)
        self.store.log_quote(now, None, "buy", p["mint"], tokens)
        if not tokens:
            p["tries"] += 1
            p["last_try"] = now
            return
        del self.pending_buys[p["message_id"]]
        t = {"id": None, "message_id": p["message_id"], "mint": p["mint"], "posted": p["posted"], "bought_at": now,
             "cost": self.size + FEE_LAMPORTS, "tokens": tokens, "best_r": None, "last_value": None, "last_ok": now,
             "last_check": now, "last_fill_try": None, "open": list(RULES), "pending": {}, "exits": {}}
        self.store.save_trade(t)
        self.by_id[t["id"]] = t
        for b in self.books.values():
            b.cash -= t["cost"]
        self.log(f"callpaper: bought {p['mint']} {now - p['posted']:.0f} s after the post")
        self._after_change(now)

    def _check(self, t, now):
        t["last_check"] = now
        out = self.quotes.sell(t["mint"], t["tokens"])
        self.store.log_quote(now, t["id"], "check", t["mint"], out)
        if out is None:
            self.store.save_trade(t)
            return
        value = max(out - FEE_LAMPORTS, 0)
        r = value / t["cost"]
        t["best_r"] = r if t["best_r"] is None else max(t["best_r"], r)
        t["last_value"], t["last_ok"] = value, now
        for rule in t["open"]:
            if rule not in t["pending"]:
                why = price_reason(rule, r, t["best_r"])
                if why:
                    t["pending"][rule] = [why, now]
        self.store.save_trade(t)
        self._after_change(now)

    def _fill(self, t, now):
        out = self.quotes.sell(t["mint"], t["tokens"])
        self.store.log_quote(now, t["id"], "fill", t["mint"], out)
        if out is None:
            t["last_fill_try"] = now
            self.store.save_trade(t)
            return
        value = max(out - FEE_LAMPORTS, 0)
        t["last_value"], t["last_ok"], t["last_fill_try"] = value, now, None
        for rule, (why, trig) in list(t["pending"].items()):
            if now >= trig + FILL_DELAY_S:
                self._close(t, rule, why, value, now)
        self.store.save_trade(t)
        self._after_change(now)

    def _close(self, t, rule, why, value, now):
        t["exits"][rule] = [why, value, now]
        t["open"].remove(rule)
        t["pending"].pop(rule, None)
        self.books[rule].cash += value
        self.books[rule].closed += 1
        self.log(f"callpaper: {rule} sold {t['mint']} ({why}) at {value / t['cost']:.2f}x")

    # ------------------------------------------------------------ money checks + the verdict (section 4)

    def _after_change(self, now):
        if self.status_word == RUNNING:
            bal = self.balance("A")
            if bal < self.min_a:
                self.min_a = bal
                self.store.set_meta(min_a=bal)
            if bal < LINE * self.start_lamports:
                self._set_verdict("FAILED", now)
            elif self.books["A"].closed >= JUDGE_AFTER:
                self._set_verdict("PASSED" if bal > self.start_lamports else "NOT PASSED (no profit)", now)
        if now - self.last_balance_log >= 60:
            self.last_balance_log = now
            for rule in RULES:
                self.store.log_balance(now, rule, self.balance(rule))

    def _set_verdict(self, word, now):
        self.status_word, self.verdict_at = word, now
        self.store.set_meta(verdict=word, verdict_at=now)
        self.log(f"callpaper: VERDICT {word} (rule A balance ${self.usd(self.balance('A')):.2f}); no new buys")
