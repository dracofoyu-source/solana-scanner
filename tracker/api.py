"""Read-only local web service for the owner's browser extension (127.0.0.1 only, GET only, no CORS headers).

GET /api/status            -> is the tracker recording, coins in the last hour / 24 h, last launch seen, and
                              whether its live alerts part is on and how many ideas can alert
                              ("live": {"on", "text", "ideas", "practice": {"version", "why_off"}}; the practice
                              version making practice picks, or null -- and then why not, in plain words)
GET /api/coin/<mint>       -> what the tracker knows about one coin (or {"known": false})
GET /api/alerts            -> the live alerts (newest first, ?limit=), with their reasons and 24 h grades
GET /api/scorecard         -> the honest scorecard of the live ideas (?format=text: one line for reports); kept
                              for CARD_TTL_S, so a page polling every few seconds costs one build a half-minute
GET /api/practice          -> practice picks (learning only, never a buy signal): the current practice version,
                              whether the tracker really runs it ("running", "why_off" -- current.json naming a
                              version doesn't mean it could be loaded), every version's results (each coin counted
                              once per version; "capped" = picks the daily safety cap dropped), the latest picks and
                              their scorecard in practice words, never "Proven" (tracker/practice.py card()); kept
                              for CARD_TTL_S like the scorecard (rebuilt at once when the tracker's practice state
                              changes)
The database is opened read-only per request; with WAL, the tracker's writes never block these reads.
"""
import json
import math
import re
import socket
import sys
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlsplit

from tracker.alerts import ALERT_COLS, GRADE_COLS
from tracker.config import API_RETRY_S, DEX_URL

# "Running now" (owner, 15 Oct): biggest 1-hour rise among today's busy coins, fresh DexScreener prices.
RUN_MIN_MC, RUN_MIN_VOL_H1 = 10_000, 2_000   # dollars: keeps tiny dust coins off the top
RUN_MIN_RISE_PCT = 20                        # "running" means a real rise, not a big coin drifting +2%
RUN_TOP, RUN_CANDIDATES, RUN_TTL_S = 10, 60, 60
RUN_FRESH_SLOTS, RUN_FRESH_S = 20, 1800       # of the 60, up to 20 go to coins snapshotted in the last 30 min
RUN_STALE_MAX_S = 600                         # an older list isn't "running now": say prices are unavailable
RUN_HEADER = "X-Runner-Tracker"               # only the extension sends it; a web page can't without a CORS preflight

CARD_TTL_S = 30
_card_cache = {}
_practice_cache = {}
_card_lock = threading.Lock()
PRACTICE_ALERTS = 60          # the latest practice picks /api/practice lists

MINT_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


class _Server(ThreadingHTTPServer):
    # http.server sets SO_REUSEADDR, which on Windows lets a second program bind a port already in use.
    allow_reuse_address = False
    daemon_threads = True
    log = staticmethod(print)

    def handle_error(self, request, client_address):
        """A browser dropping a connection is normal: say nothing. Anything else: one log line, no traceback
        (stderr goes to tracker.err, which the health check watches for real crashes)."""
        e = sys.exc_info()[1]
        if isinstance(e, (ConnectionError, TimeoutError)):
            return
        self.log(f"api request error {type(e).__name__}: {str(e)[:150]}")

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):          # Windows: refuse to share the port
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def _ro(db_path):
    uri = "file:" + quote(Path(db_path).as_posix(), safe="/:") + "?mode=ro"
    db = sqlite3.connect(uri, uri=True, timeout=1)
    db.row_factory = sqlite3.Row
    return db


ALERTS_MAX = 500
# every column but the clue row (the biggest by far, never sent): the extension asks for up to 500 every 30 s
ALERT_LIST_COLS = ", ".join(("id",) + tuple(c for c in ALERT_COLS if c != "row") + GRADE_COLS)


def alerts_info(db_path, limit=100, book="alerts.db"):
    """The newest live alerts (book="practice.db": practice picks) with their coin's name and ticker; grade fields
    are empty until 24 h have passed."""
    data_dir = Path(db_path).parent
    if not (data_dir / book).exists():
        return {"alerts": []}
    db = _ro(data_dir / book)
    try:
        rows = [dict(r) for r in db.execute(f"SELECT {ALERT_LIST_COLS} FROM alerts ORDER BY alert_ts DESC, id DESC LIMIT ?",
                                            (max(1, min(int(limit), ALERTS_MAX)),))]
    finally:
        db.close()
    names = {}
    if rows:
        db = _ro(db_path)
        try:
            mints = sorted({r["mint"] for r in rows})
            names = {m: (n, s) for m, n, s in db.execute(
                f"SELECT mint, name, symbol FROM coins WHERE mint IN ({','.join('?' * len(mints))})", mints)}
        finally:
            db.close()
    for r in rows:
        r["reasons"] = json.loads(r.get("reasons") or "[]")
        r["name"], r["symbol"] = names.get(r["mint"], (None, None))
        r["age_at_alert_s"] = round(r["alert_ts"] - r["created"], 1)
    return {"alerts": rows}


def scorecard_info(db_path, now, as_text=False):
    from tracker.scorecard import load, text
    data_dir = Path(db_path).parent
    key = str(data_dir.resolve())
    with _card_lock:
        hit = _card_cache.get(key)
    if hit and 0 <= now - hit[0] < CARD_TTL_S:
        card = hit[1]
    else:
        card = load(data_dir, data_dir.parent / "lab", now)
        with _card_lock:
            _card_cache[key] = (now, card)
    return {"text": text(card)} if as_text else card


def practice_info(db_path, now, tracker=None):
    """Practice picks (learning only, never a buy signal) -- tracker/practice.py card() plus the latest picks.
    tracker: the live part's practice state ({"version", "why_off"} from live_status), None when unknown."""
    from tracker.practice import BOOK_FILE, card
    data_dir = Path(db_path).parent
    key = str(data_dir.resolve())
    state = None if tracker is None else (tracker.get("version"), tracker.get("why_off"))
    with _card_lock:
        hit = _practice_cache.get(key)
    if hit and 0 <= now - hit[0] < CARD_TTL_S and hit[1] == state:
        return hit[2]
    out = card(data_dir, data_dir.parent / "lab", now, tracker=tracker)
    if out["by_version"]:
        out["alerts"] = alerts_info(db_path, PRACTICE_ALERTS, book=BOOK_FILE)["alerts"]
    with _card_lock:
        _practice_cache[key] = (now, state, out)
    return out


def _tracker_practice(live_status):
    """The live part's practice state for /api/practice: {"version", "why_off"}; None when no live part was given."""
    if live_status is None:
        return None
    try:
        got = live_status().get("practice") or {}
        return {"version": got.get("version"), "why_off": got.get("why_off")}
    except Exception:  # noqa: BLE001 -- the page must answer anyway
        return {"version": None, "why_off": "the tracker's live part can't be read"}


def status_info(db_path, now):
    db = _ro(db_path)
    try:
        total, hour, day, last = db.execute(
            "SELECT COUNT(*), SUM(created >= ?), SUM(created >= ?), MAX(created) FROM coins",
            (now - 3600, now - 86400)).fetchone()
    finally:
        db.close()
    return {"running": True, "coins_total": total, "coins_last_hour": hour or 0, "coins_24h": day or 0,
            "last_launch": last, "now": now}


def coin_info(db_path, mint, now):
    db = _ro(db_path)
    try:
        c = db.execute("SELECT * FROM coins WHERE mint=?", (mint,)).fetchone()
        if c is None:
            return {"known": False, "mint": mint}
        c = dict(c)
        snaps = c.get("snaps")
        if not snaps:                                  # older database without the counter
            snaps = db.execute("SELECT COUNT(*) FROM checkpoints WHERE mint=? AND kind='dex' AND state=2",
                               (mint,)).fetchone()[0]
        rows = db.execute("SELECT * FROM grades WHERE mint=? ORDER BY audit, moment", (mint,)).fetchall()
        normal = [g for g in rows if not g["audit"]]
        grades = [{"moment": g["moment"], "runner": bool(g["runner"]), "mins_to_10x": g["mins_to_10x"],
                   "peak_x": round(g["peak"] / g["entry"], 2) if g["entry"] else None, "p24": g["p24"],
                   "audit": bool(g["audit"])}
                  for g in (normal or rows)]           # weekly spot-check grades only when there's nothing else
    finally:
        db.close()
    return {"known": True, "mint": mint, "name": c.get("name"), "symbol": c.get("symbol"), "created": c["created"],
            "age_min": round((now - c["created"]) / 60, 1), "instant": bool(c.get("instant")),
            "graduated_at": c.get("migrated"), "peak_m5": c.get("peak_m5"), "last_m5": c.get("last_m5"),
            "last_h1": c.get("last_h1"), "dead": bool(c.get("dead")), "trades_saved": c.get("trades_saved") or 0,
            "trade_fetches": c.get("trade_fetches") or 0, "snapshots": snaps, "graded": c.get("graded") or 0,
            "grades": grades}


def running_candidates(db_path, now, limit=RUN_CANDIDATES):
    """Today's coins that are still alive and were busy (copycat instant coins left out), busiest first."""
    base = ("SELECT mint, symbol, name, created, migrated FROM coins WHERE created >= ? AND COALESCE(instant, 0) = 0 "
            "AND COALESCE(dead, 0) = 0 AND (COALESCE(last_h1, 0) >= 50 OR COALESCE(peak_m5, 0) >= 30 "
            "OR migrated IS NOT NULL OR COALESCE(last_m5, 0) >= 30)")
    db = _ro(db_path)
    try:
        # snapshot ages are spaced out, so "busiest" can be stale: keep some slots for coins seen busy recently
        fresh = db.execute(base + " AND last_snap >= ? ORDER BY COALESCE(last_m5, 0) DESC LIMIT ?",
                           (now - 86400, now - RUN_FRESH_S, RUN_FRESH_SLOTS)).fetchall()
        busiest = db.execute(base + " ORDER BY COALESCE(last_h1, 0) DESC, COALESCE(peak_m5, 0) DESC LIMIT ?",
                             (now - 86400, limit)).fetchall()
    finally:
        db.close()
    out, seen = [], set()
    for r in list(fresh) + list(busiest):
        if r["mint"] not in seen and len(out) < limit:
            seen.add(r["mint"])
            out.append(dict(r))
    return out


def _num(v):
    return v if isinstance(v, (int, float)) and math.isfinite(v) else None


def rank_running(cands, pairs, now, top=RUN_TOP):
    """Biggest 1-hour rise first; only coins with real size and trading (see RUN_MIN_*)."""
    best = {}
    for p in pairs or []:
        if not isinstance(p, dict):
            continue
        m = (p.get("baseToken") or {}).get("address")
        if not m:
            continue
        vol = _num((p.get("volume") or {}).get("h1")) or 0
        swap = p.get("dexId") != "pumpfun"            # after graduation the bonding-curve pair is dead: prefer the AMM
        key = (swap, vol)
        if m not in best or key > best[m][0]:
            best[m] = (key, p)
    out = []
    for c in cands:
        if c["mint"] not in best:
            continue
        (_, vol), p = best[c["mint"]]
        mc = _num(p.get("marketCap")) or _num(p.get("fdv")) or 0
        change = p.get("priceChange") or {}
        h1 = _num(change.get("h1"))
        if h1 is None or h1 < RUN_MIN_RISE_PCT or mc < RUN_MIN_MC or vol < RUN_MIN_VOL_H1:
            continue
        out.append({"mint": c["mint"], "symbol": c["symbol"], "name": c["name"],
                    "age_min": round((now - c["created"]) / 60, 1), "mc": mc, "change_h1": h1,
                    "change_m5": _num(change.get("m5")), "vol_h1": vol, "graduated": c["migrated"] is not None})
    out.sort(key=lambda r: -r["change_h1"])
    return out[:top]


class RunningCache:
    """Fresh prices at most once a minute (2 DexScreener calls), shared by every pop-up open."""

    def __init__(self, fetch_pairs, clock=time.time, ttl=RUN_TTL_S):
        self.fetch, self.clock, self.ttl = fetch_pairs, clock, ttl
        self.lock = threading.Lock()
        self.last, self.at, self.failed_at = None, None, None
        self.stats = {"ok": 0, "failed": 0}           # refreshes, for the tracker's status line

    def _fallback(self, now):
        if self.last is not None and now - self.last["updated"] <= RUN_STALE_MAX_S:
            return {**self.last, "now": now, "stale": True}
        return {"updated": None, "now": now, "coins": [], "error": "prices unavailable right now"}

    def get(self, db_path):
        now = self.clock()
        with self.lock:
            if self.last is not None and now - self.at < self.ttl:
                return {**self.last, "now": now}
            if self.failed_at is not None and now - self.failed_at < self.ttl:
                return self._fallback(now)            # failed recently: don't ask DexScreener again for a minute
            cands = running_candidates(db_path, now)
            mints = [c["mint"] for c in cands]
            pairs = []
            for i in range(0, len(mints), 30):
                got = self.fetch(mints[i:i + 30])
                if got is None:                        # DexScreener didn't answer: keep the last good list (if recent)
                    self.failed_at = now
                    self.stats["failed"] += 1
                    return self._fallback(now)
                pairs.extend(got)
            self.last, self.at, self.failed_at = {"updated": now, "coins": rank_running(cands, pairs, now)}, now, None
            self.stats["ok"] += 1
            return {**self.last, "now": now}


def dex_fetcher(http):
    def fetch(mints):
        # on demand: one try, never wait out a 429 or queue. In the tracker the DexScreener bucket gives these calls
        # their own small allowance (config DEX_LIST_*), so a busy snapshotter can't leave them without a token.
        status, data = http.get_json(DEX_URL + ",".join(mints), wait=False, max_tries=1)
        return data if status == 200 and isinstance(data, list) else None
    return fetch


def make_server(db_path, port, host="127.0.0.1", clock=time.time, stats=None, log=print, running=None,
                live_status=None):
    stats = stats if stats is not None else {"requests": 0}

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _host_ok(self):
            # DNS rebinding: a web page can point its own name at 127.0.0.1 -- only accept our own address.
            port = self.server.server_address[1]
            return self.headers.get("Host", "") in (f"127.0.0.1:{port}", f"localhost:{port}")

        def do_GET(self):  # noqa: N802 -- http.server's naming
            stats["requests"] = stats.get("requests", 0) + 1
            if not self._host_ok():
                return self._send(403, {"error": "forbidden"})
            parts = urlsplit(self.path)
            path = parts.path
            query = dict(p.split("=", 1) for p in parts.query.split("&") if "=" in p)
            try:
                if path == "/api/status":
                    out = status_info(db_path, clock())
                    if live_status is not None:
                        try:
                            out["live"] = {"practice": {"version": None}, **live_status()}
                        except Exception:  # noqa: BLE001 -- the status page must answer anyway
                            out["live"] = {"on": False, "text": "unknown", "ideas": 0, "practice": {"version": None}}
                    return self._send(200, out)
                if path == "/api/alerts":
                    limit = query.get("limit", "100")
                    return self._send(200, alerts_info(db_path, int(limit) if limit.isascii() and limit.isdecimal()
                                                       else 100))
                if path == "/api/scorecard":
                    return self._send(200, scorecard_info(db_path, clock(), query.get("format") == "text"))
                if path == "/api/practice":
                    return self._send(200, practice_info(db_path, clock(), _tracker_practice(live_status)))
                if path == "/api/running":
                    if self.headers.get(RUN_HEADER) != "1":
                        return self._send(403, {"error": "forbidden"})
                    if running is None:
                        return self._send(503, {"error": "running list not available"})
                    return self._send(200, running.get(db_path))
                if path.startswith("/api/coin/"):
                    mint = path[len("/api/coin/"):]
                    if not MINT_RE.fullmatch(mint):
                        return self._send(400, {"error": "not a Solana coin address"})
                    return self._send(200, coin_info(db_path, mint, clock()))
                return self._send(404, {"error": "unknown path"})
            except sqlite3.Error:
                return self._send(503, {"error": "tracker database unavailable"})
            except Exception as e:  # noqa: BLE001 -- e.g. a damaged lab file: answer, don't drop the connection
                return self._send(500, {"error": f"internal error ({type(e).__name__})"})

        def _not_allowed(self):
            self._send(405, {"error": "read-only: GET only"})

        do_POST = do_PUT = do_DELETE = do_PATCH = _not_allowed  # noqa: N815

        def log_message(self, *args):       # keep the tracker's log clean
            pass

    server = _Server((host, port), Handler)
    server.log = log
    return server


class ApiThread(threading.Thread):
    """Runs the service; if the port is taken it logs once and retries every API_RETRY_S (the tracker carries on)."""

    def __init__(self, db_path, port, log=print, retry_s=API_RETRY_S, running=None, live_status=None):
        super().__init__(daemon=True, name="api")
        self.db_path, self.port_wanted, self.log, self.retry_s = db_path, port, log, retry_s
        self.running, self.live_status = running, live_status
        self.stop = threading.Event()
        self.stats = {"requests": 0, "bind_failures": 0, "up": False}
        self.port = None

    def run(self):
        failing = False
        while not self.stop.is_set():
            try:
                server = make_server(self.db_path, self.port_wanted, stats=self.stats, log=self.log,
                                     running=self.running, live_status=self.live_status)
            except OSError as e:
                self.stats["bind_failures"] += 1
                if not failing:
                    self.log(f"api: can't use 127.0.0.1:{self.port_wanted} ({e}); retrying every {self.retry_s}s")
                failing = True
                self.stop.wait(self.retry_s)
                continue
            self.port = server.server_address[1]
            self.stats["up"] = True
            self.log(f"api listening on 127.0.0.1:{self.port}")
            serving = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.5}, daemon=True)
            serving.start()
            self.stop.wait()
            server.shutdown()
            server.server_close()
            self.stats["up"] = False
            return
