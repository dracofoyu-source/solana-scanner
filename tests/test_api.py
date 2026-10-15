import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import contextlib
import hashlib
import io
import json
import socket
import tempfile
import threading
import urllib.error
import urllib.request
from tests._t import run
from tracker.api import coin_info, make_server, status_info
from tracker.store import Store

NOW = 1792040000.0
KNOWN = "KnownCoin" + "1" * 35          # 44 base58 characters
OTHER = "OtherCoin" + "2" * 35
UNKNOWN = "UnknownCoin" + "3" * 33
AUDITED = "AuditedCoin" + "4" * 33


def fixture():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    s = Store(pathlib.Path(d.name))
    s.add_coin({"mint": KNOWN, "created": NOW - 720, "name": "Goose", "symbol": "GOOSE", "migrated": NOW - 600,
                "peak_m5": 40, "last_m5": 12, "last_h1": 90, "trades_saved": 1500, "trade_fetches": 1, "graded": 1})
    s.add_coin({"mint": OTHER, "created": NOW - 7200, "instant": 1})
    for a in (1, 2, 3, 5, 10):
        s.schedule(KNOWN, "dex", a, NOW - 700 + a)
        s.finish(KNOWN, "dex", a, 2)
    s.schedule(KNOWN, "dex", 60, NOW + 3000)                      # still pending: not counted
    s.put_grade(KNOWN, 2, {"alertable": 1, "entry": 1.0, "peak": 14.2, "runner": 1, "mins_to_10x": 18.0,
                           "dip": 0.9, "p24": 0.3, "coarse": 0, "graduated": 1, "instant": 0})
    s.put_grade(KNOWN, 10, {"alertable": 1, "entry": 5.0, "peak": 9.0, "runner": 0, "mins_to_10x": None,
                            "dip": 0.5, "p24": 0.1, "coarse": 0, "graduated": 1, "instant": 0})
    s.update_coin(KNOWN, snaps=5)
    s.add_coin({"mint": AUDITED, "created": NOW - 40 * 3600, "graded": 1})
    s.put_grade(AUDITED, 2, {"alertable": 1, "entry": 1.0, "peak": 3.0, "runner": 0, "mins_to_10x": None, "dip": 0.8,
                             "p24": 0.2, "coarse": 1, "graduated": 0, "instant": 0, "audit": 1})
    s.close()
    return d, pathlib.Path(d.name) / "tracker.db"


def serve(db):
    srv = make_server(db, 0, clock=lambda: NOW)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def get(url, method="GET"):
    req = urllib.request.Request(url, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, dict(r.headers), json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), json.loads(e.read() or b"null")


def test_status_counts():
    d, db = fixture()
    st = status_info(db, NOW)
    assert st["running"] is True and st["coins_total"] == 3 and st["coins_last_hour"] == 1 and st["coins_24h"] == 2
    assert st["last_launch"] == NOW - 720


def test_known_coin_fields_and_grades():
    d, db = fixture()
    c = coin_info(db, KNOWN, NOW)
    assert c["known"] is True and c["name"] == "Goose" and c["age_min"] == 12.0
    assert c["instant"] is False and c["graduated_at"] == NOW - 600 and c["dead"] is False
    assert (c["peak_m5"], c["last_m5"], c["last_h1"], c["trades_saved"], c["snapshots"], c["graded"]) == (40, 12, 90, 1500, 5, 1)
    assert c["grades"] == [
        {"moment": 2, "runner": True, "mins_to_10x": 18.0, "peak_x": 14.2, "p24": 0.3, "audit": False},
        {"moment": 10, "runner": False, "mins_to_10x": None, "peak_x": 1.8, "p24": 0.1, "audit": False}]


def test_unknown_coin():
    d, db = fixture()
    assert coin_info(db, UNKNOWN, NOW) == {"known": False, "mint": UNKNOWN}


def test_http_endpoints():
    d, db = fixture()
    srv, base = serve(db)
    try:
        code, headers, body = get(base + "/api/status")
        assert code == 200 and body["coins_total"] == 3 and headers["Content-Type"] == "application/json"
        code, headers, body = get(base + f"/api/coin/{KNOWN}")
        assert code == 200 and body["known"] is True
        assert not any(k.lower().startswith("access-control") for k in headers)      # web pages can't read it
    finally:
        srv.shutdown(); srv.server_close()


def test_bad_mint_400_unknown_path_404_post_405():
    d, db = fixture()
    srv, base = serve(db)
    try:
        assert get(base + "/api/coin/not-a-mint!")[0] == 400
        assert get(base + "/api/coin/" + "0" * 44)[0] == 400                          # 0 isn't base58
        assert get(base + "/api/whatever")[0] == 404
        assert get(base + "/api/status", method="POST")[0] == 405
    finally:
        srv.shutdown(); srv.server_close()


def test_read_only():
    d, db = fixture()
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    srv, base = serve(db)
    try:
        for _ in range(10):
            get(base + "/api/status"); get(base + f"/api/coin/{KNOWN}")
    finally:
        srv.shutdown(); srv.server_close()
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before


def test_db_unavailable_returns_503():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    srv, base = serve(pathlib.Path(d.name) / "missing.db")
    try:
        code, _, body = get(base + "/api/status")
        assert code == 503 and body == {"error": "tracker database unavailable"}
    finally:
        srv.shutdown(); srv.server_close()



def raw_get(port, host_header):
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sk:
        sk.sendall(f"GET /api/status HTTP/1.1\r\nHost: {host_header}\r\nConnection: close\r\n\r\n".encode())
        return sk.recv(4096).decode(errors="replace").split("\r\n", 1)[0]


def test_foreign_host_header_refused():
    # a web page using DNS rebinding reaches 127.0.0.1 with its own host name: refuse before touching the database
    d, db = fixture()
    srv, base = serve(db)
    port = srv.server_address[1]
    try:
        assert raw_get(port, f"attacker.example:{port}").endswith("403 Forbidden")
        assert raw_get(port, f"127.0.0.1:{port}").endswith("200 OK")
        assert raw_get(port, f"localhost:{port}").endswith("200 OK")
    finally:
        srv.shutdown(); srv.server_close()


def test_snapshot_count_survives_pruning():
    d, db = fixture()
    assert coin_info(db, KNOWN, NOW)["snapshots"] == 5          # from the durable per-coin counter


def test_audit_grades_shown_when_no_normal_grades():
    d, db = fixture()
    g = coin_info(db, AUDITED, NOW)["grades"]
    assert g == [{"moment": 2, "runner": False, "mins_to_10x": None, "peak_x": 3.0, "p24": 0.2, "audit": True}]


def test_dropped_connections_dont_spam_stderr():
    d, db = fixture()
    logs = []
    srv = make_server(db, 0, log=logs.append)
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        try:
            raise ConnectionResetError(10054, "reset by peer")
        except ConnectionResetError:
            srv.handle_error(None, ("127.0.0.1", 1))
        try:
            raise ValueError("unexpected")
        except ValueError:
            srv.handle_error(None, ("127.0.0.1", 1))
    srv.server_close()
    assert err.getvalue() == ""                                  # nothing in tracker.err
    assert len(logs) == 1 and "ValueError" in logs[0]            # a real error is one log line


if __name__ == "__main__": run(globals())
