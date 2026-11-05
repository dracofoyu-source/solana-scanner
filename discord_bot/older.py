"""Older-coin SHADOW check (owner, 25 Oct 23:59 UTC: "can you add it"; design: research/callouts/older_coins/DESIGN.md).

Coins older than 24 h that are running at $300K-$30M never reach the bot: the tracker only follows pump.fun launches for
their first day. A backtest couldn't settle whether calling them would beat the callouts, so this only RECORDS what a
call rule would have picked from Jupiter's free trending lists, and prices each pick for 72 h. It NEVER posts: this
module imports nothing from Discord and makes no channel or webhook calls; it writes only its own three files in
data/discord/:
  older_shadow.jsonl         one line per would-be call (signal time, mint, MC, liquidity, age, launchpad, list, rank,
                             Good/OK/Weak rating, the vol/MC it was rated on, organic score, holders, price)
  older_shadow_prices.jsonl  the price of every open pick every 15 minutes for 72 h (DexScreener, 30 coins a call)
  older_shadow_skips.jsonl   coins in the size band that a filter left out, with the reason (once per coin and reason
                             a day)
Part 2 (RULES section 11, research/callouts/older_guard/RULES.md): per pick, up to 2 coins from the same list and cycle
that passed every check except the call rule (rise / volume / falling) are drawn as controls (seed: the cycle time;
each coin once ever) and priced for 72 h exactly like picks; still nothing posts:
  older_shadow_controls.jsonl         one line per control (pair = Jupiter's first pool, the checks failed, the pick)
  older_shadow_controls_prices.jsonl  the controls' 15-minute prices (same fields as older_shadow_prices.jsonl)
  older_shadow_census.jsonl           one line per poll: each listed coin, a bit per failed check (balance only)
Both price logs carry priceNative (pxn), 1 h volume, 1 h buys / sells, liquidity and the pair address.
It runs in its own daemon thread with its own HTTP session and read-only database connections, so a slow or failing
list can't delay or stop the callouts; every error is caught and logged. Off: data/discord/OLDER_OFF (checked every
cycle) or OLDER_ENABLED = False. Scored by research/callouts/older_coins/score_shadow.py."""
import atexit
import json
import math
import random
import re
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import requests

from discord_bot import tuner
from discord_bot.score import rating, unbacked
from tracker.api import RUN_MIN_RISE_PCT, RUN_MIN_VOL_H1
from tracker.config import DB_PATH as TRACKER_DB

OLDER_ENABLED = True
JUP = "https://lite-api.jup.ag/tokens/v2"
DEX = "https://api.dexscreener.com/tokens/v1/solana/"
LISTS = (("toptrending_1h", f"{JUP}/toptrending/1h?limit=100"),
         ("toporganicscore_1h", f"{JUP}/toporganicscore/1h?limit=100"))
ALLOWED_HOSTS = ("lite-api.jup.ag", "api.dexscreener.com")       # the only places this module talks to
LIST_GAP_S = 3.5               # lite-api answered 429 after ~8 calls at 1 s spacing; 3 s ran clean (25 Oct)
POLL_S, PRICE_S, TICK_S = 600, 900, 30
MIN_AGE_S = 86400
MC_LO, MC_HI = 300e3, 30e6
MIN_LIQ = 50e3                 # at $300K-$1M the median pool held ~$69K: a $1K buy already fills ~3% worse
CALL_MIN_CHG_M5 = -10          # = core.CALL_MIN_CHG_M5: not called while falling hard right now (a test keeps them equal)
PRICE_FOR_S = 72 * 3600
DEDUPE_S = 86400               # one would-be call per coin a day, like the posts
BATCH = 30                     # DexScreener /tokens/v1: 30 coins a call
BACKOFF_S, BACKOFF_MAX_S = 60, 1800
LIST_MAX = 100                 # items read from each list answer (they ask for 100)
NEW_PER_POLL, OPEN_MAX = 20, 300   # would-be calls per poll / coins priced at once: DexScreener stays ~10 calls a round
BODY_MAX, CALL_S = 5_000_000, 30   # an answer may be at most 5 MB and take at most 30 s in all
FIRST_POLL_S = 90              # after a (re)start: a crash-looping bot can't hammer the lists
NAME_RE = re.compile(r"[^A-Za-z0-9 ._-]")   # names go to the file only, never the log
MINT_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")   # a Solana address, nothing else goes in a URL or file
TEXT_RE = re.compile(r"[^A-Za-z0-9._-]")   # no spaces: a symbol like "x status y" could pass for the
                                          # bot's heartbeat line in bot.out (the health check greps " status ")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36"


def _num(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if x == x and abs(x) != float("inf") else None


def _text(s, cap):
    """A token's own name / symbol, made harmless: no newlines or odd characters (they could fake a status line
    in bot.out, which the health check reads), at most `cap` characters."""
    return TEXT_RE.sub("", str(s or ""))[:cap]


def _dict(x):
    return x if isinstance(x, dict) else {}


def _iso(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def _ro(path):
    return sqlite3.connect("file:" + quote(Path(path).as_posix(), safe="/:") + "?mode=ro", uri=True, timeout=2)


class _Answer:
    def __init__(self, code, body):
        self.status_code, self._body = code, body

    def json(self):
        return json.loads(self._body)


def _capped_get(sess, url):
    """GET with a 5 MB / 30 s ceiling (requests' timeout is per read: a server dripping bytes could hold it for ever)."""
    t0 = time.monotonic()
    with sess.get(url, timeout=15, stream=True) as r:
        buf = bytearray()
        for chunk in r.iter_content(65536):
            buf += chunk
            if len(buf) > BODY_MAX or time.monotonic() - t0 > CALL_S:
                return _Answer("too big or too slow", b"null")
        return _Answer(r.status_code, bytes(buf))


def coin_view(x, now):
    """One Jupiter token -> the numbers the filters and the rating use (None where Jupiter gave nothing)."""
    s1, s6, s24 = _dict(x.get("stats1h")), _dict(x.get("stats6h")), _dict(x.get("stats24h"))
    created = _iso(_dict(x.get("firstPool")).get("createdAt")) or _iso(x.get("createdAt"))
    vol1h = (_num(s1.get("buyVolume")) or 0) + (_num(s1.get("sellVolume")) or 0)
    on_curve = x.get("launchpad") == "pump.fun" and not x.get("graduatedAt")
    mint = x.get("id") if isinstance(x.get("id"), str) and MINT_RE.match(x["id"]) else None
    return {"mint": mint, "symbol": _text(x.get("symbol"), 16), "name": NAME_RE.sub("", str(x.get("name") or ""))[:40],
            "mc": _num(x.get("mcap")),
            "fdv": _num(x.get("fdv")), "liq": _num(x.get("liquidity")),
            "age_h": round((now - created) / 3600, 1) if created else None, "age_s": now - created if created else None,
            "launchpad": _text(x.get("launchpad"), 24) or None, "ch5m": _num(_dict(x.get("stats5m")).get("priceChange")),
            "vol1h": round(vol1h, 2), "ch1": _num(s1.get("priceChange")), "ch6": _num(s6.get("priceChange")),
            "ch24": _num(s24.get("priceChange")), "organic": _num(x.get("organicScore")),
            "holders": _num(x.get("holderCount")), "price": _num(x.get("usdPrice")),
            "dex": "pumpfun" if on_curve else "graduated"}


def as_pair(v):
    """The coin in the DexScreener-pair shape score.rating / score.unbacked read."""
    return {"mc": v["mc"], "fdv": v["fdv"] or v["mc"], "vol": {"h1": v["vol1h"]}, "dex": v["dex"],
            "liq": v["liq"], "chg": {"h1": v["ch1"]}}


CHECKS = ("band", "liquidity", "rise", "volume", "falling", "instant", "unbacked", "posted")   # census bit i = CHECKS[i]
CALL_RULE = frozenset(("rise", "volume", "falling"))   # a control failed only these (RULES section 11)
CTRL_PER_PICK = 2


def fails(v, now, known, instant):
    """Every check the coin fails, in check order; none is skipped (the census and the controls need them all)."""
    out = []
    if not v["mint"] or v["age_s"] is None or v["age_s"] < MIN_AGE_S or v["mc"] is None or \
            not (MC_LO <= v["mc"] < MC_HI):
        out.append("band")
    if v["liq"] is None or v["liq"] < MIN_LIQ:
        out.append("liquidity")
    if v["ch1"] is None or v["ch1"] < RUN_MIN_RISE_PCT:
        out.append("rise")
    if v["vol1h"] < RUN_MIN_VOL_H1:
        out.append("volume")
    if v["ch5m"] is not None and v["ch5m"] <= CALL_MIN_CHG_M5:
        out.append("falling")
    if v["mint"] in instant:
        out.append("instant")
    if unbacked(as_pair(v)):
        out.append("unbacked")
    if v["mint"] in known:
        out.append("posted")
    return out


def check(v, now, known, instant):
    """None when the coin is a would-be call, else why not. Coins outside the age / size band return "band" (not logged)."""
    f = fails(v, now, known, instant)
    return f[0] if f else None


def draw_controls(picks, cands, now):
    """picks: [(mint, list)]; cands: {mint: list}. -> [(control, pick)]: per pick (by mint), up to 2 coins of its own
    list, each used once, drawn with random.Random(the cycle time) so the same cycle always gives the same draw."""
    rng, used, out = random.Random(int(now)), set(), []
    for pick, name in sorted(picks):
        pool = sorted(m for m, n in cands.items() if n == name and m not in used)
        for m in rng.sample(pool, min(CTRL_PER_PICK, len(pool))):
            used.add(m)
            out.append((m, pick))
    return out


class Shadow:
    def __init__(self, data_dir, state_db, tracker_db=TRACKER_DB, get=None, sleep=time.sleep, log=print, clock=time.time):
        self.data = Path(data_dir)
        self.state_db, self.tracker_db = Path(state_db), Path(tracker_db)
        self.signals_f = self.data / "older_shadow.jsonl"
        self.prices_f = self.data / "older_shadow_prices.jsonl"
        self.skips_f = self.data / "older_shadow_skips.jsonl"
        self.ctrl_f = self.data / "older_shadow_controls.jsonl"
        self.ctrl_prices_f = self.data / "older_shadow_controls_prices.jsonl"
        self.census_f = self.data / "older_shadow_census.jsonl"
        self.off_f = self.data / "OLDER_OFF"
        if get is None:
            sess = requests.Session()
            sess.headers.update({"User-Agent": UA, "Accept": "application/json"})
            get = lambda url: _capped_get(sess, url)              # noqa: E731
        self.get, self.sleep, self.log, self.clock = get, sleep, log, clock
        self.open, self.skip_seen, self.backoff, self.fails = {}, {}, {}, {}
        self.ctrl_open, self.ctrl_seen = {}, set()             # controls priced now / ever logged
        self.next_poll = self.next_price = 0.0
        self.price_round = 0
        self.counts = {"polls": 0, "signals": 0, "skips": 0, "prices": 0, "errors": 0}
        self._reload()

    # ---- state from our own file (a restart keeps pricing the open picks and doesn't call them twice)
    def _reload(self):
        now = self.clock()
        try:                                                    # controls: the whole file (each coin once ever)
            with open(self.ctrl_f, "rb") as f:
                for line in f.read().decode("utf-8", errors="replace").splitlines():
                    try:
                        r = json.loads(line)
                        m, t = r.get("mint"), r.get("t")
                        if isinstance(m, str) and MINT_RE.match(m):
                            self.ctrl_seen.add(m)
                            if isinstance(t, (int, float)) and math.isfinite(t) and now - PRICE_FOR_S <= t <= now + 60:
                                self.ctrl_open[m] = max(self.ctrl_open.get(m, 0), t)
                    except Exception:                           # noqa: BLE001 -- a bad line never stops the start
                        continue
        except OSError:
            pass
        try:
            with open(self.signals_f, "rb") as f:               # only the tail: the last 4 days fit easily
                f.seek(0, 2)
                f.seek(max(0, f.tell() - 2_000_000))
                text = f.read().decode("utf-8", errors="replace")
        except OSError:
            return
        for line in text.splitlines():
            try:
                r = json.loads(line)
                m, t = r.get("mint"), r.get("t")
                if isinstance(m, str) and MINT_RE.match(m) and isinstance(t, (int, float)) and math.isfinite(t) \
                        and now - PRICE_FOR_S <= t <= now + 60:
                    self.open[m] = max(self.open.get(m, 0), t)
            except Exception:                                   # noqa: BLE001 -- a bad line never stops the start
                continue

    def off(self):
        return not OLDER_ENABLED or self.off_f.exists()

    def _append(self, path, rec):
        """-> True when written. A full disk or an odd value loses this one line, never the rest of the poll."""
        try:
            line = json.dumps(rec, separators=(",", ":"), allow_nan=False)
            self.data.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
            return True
        except (OSError, ValueError, TypeError) as e:
            self.counts["errors"] += 1
            self._say(f"older shadow: could not write {path.name} ({type(e).__name__})")
            return False

    def _say(self, text):
        try:
            self.log(text)
        except Exception:                                       # noqa: BLE001 -- e.g. stdout gone at shutdown
            pass

    def _fetch(self, url, now):
        """-> parsed JSON or None. A 429 or error backs this host off (doubling, at most 30 min); never raises."""
        host = url.split("/")[2]
        if host not in ALLOWED_HOSTS:
            raise ValueError(f"older shadow may not call {host}")
        if now < self.backoff.get(host, 0):
            return None
        try:
            r = self.get(url)
            code = r.status_code
            body = r.json() if code == 200 else None
        except Exception as e:                                  # network, bad JSON: one failure, back off
            code, body = type(e).__name__, None
        if code == 200 and body is not None:
            self.fails[host] = 0
            return body
        n = self.fails.get(host, 0) + 1
        self.fails[host] = n
        self.backoff[host] = now + min(BACKOFF_S * 2 ** (n - 1), BACKOFF_MAX_S)
        self.counts["errors"] += 1
        self._say(f"older shadow: {host} answered {code}; waiting {min(BACKOFF_S * 2 ** (n - 1), BACKOFF_MAX_S)} s")
        return None

    def _known(self, now):
        """Coins the bot has posted (tracked + posted tables) or left out in the last 24 h (kv bundle_skip:<mint>, the
        memory its bundle and unbacked skips share), read-only. Unreadable -> None (no calls this cycle)."""
        try:
            db = _ro(self.state_db)
            try:
                out = {m for (m,) in db.execute("SELECT mint FROM tracked")}
                tables = {t for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if "posted" in tables:
                    out |= {m for (m,) in db.execute("SELECT mint FROM posted")}
                if "kv" in tables:
                    for k, v in db.execute("SELECT key, value FROM kv WHERE key LIKE 'bundle_skip:%'"):
                        if now - (_num(v) or 0) < DEDUPE_S:
                            out.add(k.split(":", 1)[1])
                return out
            finally:
                db.close()
        except sqlite3.Error:
            return None

    def _instant(self, mints):
        """The tracker's copycat 'instant' coins among these, read-only (the tracker never sees most older coins)."""
        out = set()
        if not mints or not self.tracker_db.exists():
            return out
        try:
            db = _ro(self.tracker_db)
            try:
                ms = sorted(mints)
                for i in range(0, len(ms), 500):
                    chunk = ms[i:i + 500]
                    out |= {m for (m,) in db.execute(
                        f"SELECT mint FROM coins WHERE COALESCE(instant, 0) = 1 AND mint IN ({','.join('?' * len(chunk))})",
                        chunk)}
            finally:
                db.close()
        except sqlite3.Error:
            pass
        return out

    def poll(self, now):
        known = self._known(now)
        if known is None:
            self._say("older shadow: state.db unreadable -- no would-be calls this cycle")
            return
        seen = {}
        for i, (name, url) in enumerate(LISTS):
            if i:
                self.sleep(LIST_GAP_S)
            body = self._fetch(url, now)
            for rank, x in enumerate(body[:LIST_MAX] if isinstance(body, list) else []):
                m = x.get("id") if isinstance(x, dict) else None
                if isinstance(m, str) and MINT_RE.match(m) and m not in seen:
                    seen[m] = (name, rank, x)
        self.counts["polls"] += 1
        self.skip_seen = {k: t for k, t in self.skip_seen.items() if now - t < DEDUPE_S}   # review: bounded
        instant = self._instant(set(seen))
        cuts = tuner.load(self.data / "tuned.json")
        new, ageless, views, census, cands = [], 0, {}, {}, {}
        for mint, (name, rank, x) in seen.items():
            try:
                v = coin_view(x, now)
                ageless += v["age_s"] is None
                f = fails(v, now, known, instant)
                why = f[0] if f else None
            except Exception:                                   # noqa: BLE001 -- one odd item, not the poll
                continue
            views[mint] = v
            census[mint] = [mint, [n for n, _ in LISTS].index(name), rank, sum(1 << CHECKS.index(c) for c in f), ""]
            if f and set(f) <= CALL_RULE and mint not in self.ctrl_seen and mint not in self.open:
                cands[mint] = name
            if why is None and (len(new) >= NEW_PER_POLL or len(self.open) >= OPEN_MAX):
                why = "cap"
            if why is None and now - self.open.get(mint, 0) < DEDUPE_S:
                why = "repeat"
            if why == "band":
                continue
            if why:
                census[mint][4] = why if why in ("cap", "repeat") else ""
                key = (mint, why)
                if now - self.skip_seen.get(key, 0) >= DEDUPE_S:
                    self.skip_seen[key] = now
                    if self._append(self.skips_f, {"t": round(now), "mint": mint, "why": why, "list": name,
                                                   "mc": v["mc"], "liq": v["liq"], "ch1": v["ch1"], "vol1h": v["vol1h"]}):
                        self.counts["skips"] += 1
                continue
            rt = rating(as_pair(v), good=cuts["good"], weak=cuts["weak"])
            rec = {"t": round(now), **{k: v[k] for k in v if k != "age_s"}, "list": name, "rank": rank,
                   "rating": rt["key"], "vol_mc": rt["vol_mc"], "cuts": cuts}
            if not self._append(self.signals_f, rec):
                continue
            self.open[mint] = now
            census[mint][4] = "pick"
            new.append(mint)
            self.counts["signals"] += 1
            self._say(f"older shadow (not posted): {mint} {v['symbol']} MC ${v['mc'] / 1e3:.0f}K "
                      f"age {v['age_h']:.0f} h 1h {v['ch1']:+.0f}% {rt['word']}")
        if seen and ageless > len(seen) / 2:                    # a changed Jupiter format would stop recording
            self._say(f"older shadow: {ageless} of {len(seen)} list coins have no readable age -- check the format")
        ctrls = []
        for m, pick in draw_controls([(p, seen[p][0]) for p in new], cands, now):
            v = views[m]
            pool = _dict(seen[m][2].get("firstPool")).get("id")
            rec = {"t": round(now), "mint": m, "list": seen[m][0], "rank": seen[m][1], "mc": v["mc"], "liq": v["liq"],
                   "age_h": v["age_h"], "price": v["price"], "ch1": v["ch1"], "vol1h": v["vol1h"], "ch5m": v["ch5m"],
                   "pair": pool if isinstance(pool, str) and MINT_RE.match(pool) else None,
                   "failed": [c for c in CHECKS if census[m][3] >> CHECKS.index(c) & 1], "pick": pick}
            self.ctrl_seen.add(m)                               # once ever, even if the line can't be written
            if self._append(self.ctrl_f, rec):
                self.ctrl_open[m] = now
                census[m][4] = "control"
                ctrls.append(m)
        if census:
            self._append(self.census_f, {"t": round(now), "checks": CHECKS, "c": list(census.values())})
        if (new or ctrls) and not self.off():                   # the first DexScreener price, right at the call
            self._price(sorted(new + ctrls), now)

    def price(self, now):
        mints = sorted({m for d in (self.open, self.ctrl_open) for m, t in d.items() if now - t <= PRICE_FOR_S})
        self.price_round += 1                                   # review: start at another batch each time, so a
        k = self.price_round % (len(mints) // BATCH + 1)        # repeating 429 can't starve the same coins
        mints = mints[k * BATCH:] + mints[:k * BATCH]
        for d in (self.open, self.ctrl_open):
            for m in [m for m, t in d.items() if now - t > PRICE_FOR_S]:
                del d[m]                                        # its 72 h are over (the record stays in the file)
        self._price(mints, now)

    def _price(self, mints, now):
        for i in range(0, len(mints), BATCH):
            chunk = mints[i:i + BATCH]
            body = self._fetch(DEX + ",".join(chunk), now)
            if body is None:
                return                                          # backing off: the next check tries again
            best = {}
            for p in body[:500] if isinstance(body, list) else []:
                if not isinstance(p, dict):
                    continue                                    # one odd pair, not the whole round
                m = _dict(p.get("baseToken")).get("address")
                liq = _num(_dict(p.get("liquidity")).get("usd")) or 0
                if isinstance(m, str) and m in chunk and (m not in best or liq > best[m][0]):
                    best[m] = (liq, p)
            for m in chunk:
                if m in best:
                    liq, p = best[m]
                    tx, pair = _dict(_dict(p.get("txns")).get("h1")), p.get("pairAddress")
                    rec = {"t": round(now), "mint": m, "px": _num(p.get("priceUsd")), "mc": _num(p.get("marketCap")),
                           "liq": liq, "vol1h": _num(_dict(p.get("volume")).get("h1")), "dex": _text(p.get("dexId"), 24),
                           "pxn": _num(p.get("priceNative")), "buys1h": _num(tx.get("buys")),
                           "sells1h": _num(tx.get("sells")),
                           "pair": pair if isinstance(pair, str) and MINT_RE.match(pair) else None}
                else:
                    rec = {"t": round(now), "mint": m, "px": None, "why": "no pair"}
                for path, held in ((self.prices_f, self.open), (self.ctrl_prices_f, self.ctrl_open)):
                    if m in held and self._append(path, rec):
                        self.counts["prices"] += 1
            if i + BATCH < len(mints):
                self.sleep(1.0)

    def step(self, now):
        """One loop turn. Never raises: a failure is logged and the next cycle tries again."""
        if self.off():
            return "off"
        for due, job, every in (("next_poll", self.poll, POLL_S), ("next_price", self.price, PRICE_S)):
            if getattr(self, due) - now > every:               # the clock went back: don't stall (review)
                setattr(self, due, now)
            if now >= getattr(self, due):
                if self.off():                                  # OLDER_OFF made during the poll: no pricing
                    return "off"
                setattr(self, due, now + every)
                try:
                    job(now)
                except Exception as e:                          # noqa: BLE001 -- never let it reach the bot
                    self.counts["errors"] += 1
                    self._say(f"older shadow: {job.__name__} failed ({type(e).__name__}: {str(e)[:120]})")
        return "ran"

    def run_forever(self, stop):
        while not stop.is_set():
            try:
                self.step(time.time())
            except Exception:                                   # noqa: BLE001 -- belt and braces
                pass
            stop.wait(TICK_S)


def start(data_dir, log=print):
    """Start the shadow check in its own daemon thread -> (Shadow, stop event), or None when it's off. Never raises."""
    if not OLDER_ENABLED:
        return None
    try:
        s = Shadow(data_dir, Path(data_dir) / "state.db", log=log)
        s.next_poll = s.next_price = time.time() + FIRST_POLL_S
        stop = threading.Event()
        atexit.register(stop.set)                               # no prints from a dying interpreter
        threading.Thread(target=s.run_forever, args=(stop,), daemon=True, name="older-shadow").start()
        log("older shadow: started (records would-be calls of older coins; never posts)")
        return s, stop
    except Exception as e:                                      # noqa: BLE001 -- the bot runs without it
        log(f"older shadow: not started ({type(e).__name__}: {str(e)[:120]})")
        return None
