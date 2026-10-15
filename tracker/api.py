"""Read-only local web service for the owner's browser extension (127.0.0.1 only, GET only, no CORS headers).

GET /api/status            -> is the tracker recording, coins in the last hour / 24 h, last launch seen
GET /api/coin/<mint>       -> what the tracker knows about one coin (or {"known": false})
The database is opened read-only per request; with WAL, the tracker's writes never block these reads.
"""
import json
import re
import socket
import sys
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlsplit

from tracker.config import API_RETRY_S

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


def make_server(db_path, port, host="127.0.0.1", clock=time.time, stats=None, log=print):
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
            path = urlsplit(self.path).path
            try:
                if path == "/api/status":
                    return self._send(200, status_info(db_path, clock()))
                if path.startswith("/api/coin/"):
                    mint = path[len("/api/coin/"):]
                    if not MINT_RE.fullmatch(mint):
                        return self._send(400, {"error": "not a Solana coin address"})
                    return self._send(200, coin_info(db_path, mint, clock()))
                return self._send(404, {"error": "unknown path"})
            except sqlite3.Error:
                return self._send(503, {"error": "tracker database unavailable"})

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

    def __init__(self, db_path, port, log=print, retry_s=API_RETRY_S):
        super().__init__(daemon=True, name="api")
        self.db_path, self.port_wanted, self.log, self.retry_s = db_path, port, log, retry_s
        self.stop = threading.Event()
        self.stats = {"requests": 0, "bind_failures": 0, "up": False}
        self.port = None

    def run(self):
        failing = False
        while not self.stop.is_set():
            try:
                server = make_server(self.db_path, self.port_wanted, stats=self.stats, log=self.log)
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
