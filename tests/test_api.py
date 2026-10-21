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
from tracker.api import RunningCache, coin_info, make_server, rank_running, running_candidates, status_info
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


def alerts_fixture(with_live=True):
    """tracker.db + alerts.db in <tmp>/v1 and the lab folder in <tmp>/lab, like data/v1 and data/lab."""
    from tracker.alerts import AlertBook
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    root = pathlib.Path(d.name)
    s = Store(root / "v1")
    s.add_coin({"mint": KNOWN, "created": NOW - 720, "name": "Goose", "symbol": "GOOSE"})
    s.close()
    book = AlertBook(root / "v1" / "alerts.db")
    book.add({"mint": KNOWN, "try_id": "H10a@T2", "freeze_id": "F1", "moment_min": 2, "created": NOW - 720,
              "due_ts": NOW - 600, "alert_ts": NOW - 598, "score": 0.0, "threshold": 0.0,
              "reasons": ["No other coin with this name in the last hour"], "row": {"same_name_1h": 0},
              "ref_price_sol": 3e-8, "ref_mc_usd": 9000, "sol_usd": 150.0})
    book.close()
    (root / "lab").mkdir()
    if with_live:
        (root / "lab" / "F1").mkdir()
        (root / "lab" / "F1" / "freeze.json").write_text(json.dumps({"tries": [{"try": "H10a@T2",
                                                                                "learn": {"base": 1 / 350}}]}))
        (root / "lab" / "live.json").write_text(json.dumps({"freeze": "F1", "tries": ["H10a@T2"]}))
    return d, root / "v1" / "tracker.db"


def test_alerts_and_scorecard_endpoints():
    d, db = alerts_fixture()
    srv, base = serve(db)
    try:
        code, _, body = get(f"{base}/api/alerts?limit=5")
        assert code == 200 and len(body["alerts"]) == 1
        a = body["alerts"][0]
        assert a["name"] == "Goose" and a["symbol"] == "GOOSE" and a["reasons"] == ["No other coin with this name in "
                                                                                    "the last hour"]
        assert a["age_at_alert_s"] == 122.0 and a["runner"] is None and "row" not in a
        assert a["try_id"] == "H10a@T2" and a["freeze_id"] == "F1" and a["sol_usd"] == 150.0 and "graded_ts" in a
        code, _, card = get(f"{base}/api/scorecard")
        assert code == 200 and card["status"] == "Unproven" and card["alerts_today"] in (0, 1)
        code, _, line = get(f"{base}/api/scorecard?format=text")
        assert code == 200 and line["text"].startswith("Runner radar: Unproven")
    finally:
        srv.shutdown()


def test_scorecard_with_nothing_live():
    d, db = alerts_fixture(with_live=False)
    srv, base = serve(db)
    try:
        code, _, line = get(f"{base}/api/scorecard?format=text")
        assert code == 200 and line["text"] == ("Runner radar: Nothing has passed the bar yet -- no idea is live "
                                                "(1 older alert(s) from ideas no longer live).")
    finally:
        srv.shutdown()


def test_odd_inputs_and_damaged_lab_files_still_answer():
    d, db = alerts_fixture()
    lab = pathlib.Path(db).parent.parent / "lab"
    srv, base = serve(db)
    try:
        for q in ("limit=%C2%B2", "limit=-1", "limit=abc", "limit=99999999999999999999"):  # "²" is a digit to isdigit()
            code, _, body = get(f"{base}/api/alerts?{q}")
            assert code == 200 and len(body["alerts"]) == 1, q
        (lab / "live.json").write_text("[1, 2]")                       # damaged: nothing is live, still an answer
        (lab / "F1" / "freeze.json").write_text('{"tries": 5}')
        from tracker import api as api_mod
        api_mod._card_cache.clear()
        code, _, card = get(f"{base}/api/scorecard")
        assert code == 200 and card["status"] == "Nothing has passed the bar yet" and card["alerts_total"] == 1
    finally:
        srv.shutdown()


def test_scorecard_is_cached_briefly():
    from tracker import api as api_mod
    d, db = alerts_fixture()
    first = api_mod.scorecard_info(db, NOW)
    (pathlib.Path(db).parent.parent / "lab" / "live.json").unlink()
    assert api_mod.scorecard_info(db, NOW + api_mod.CARD_TTL_S - 1) is first        # kept a little while
    assert api_mod.scorecard_info(db, NOW + api_mod.CARD_TTL_S + 1)["status"] == "Nothing has passed the bar yet"


def test_status_reports_the_live_part():
    d, db = fixture()
    on = {"on": True, "text": "on (live: 1 live, 0 not live; alerts today 0 UTC)", "ideas": 1}
    no_practice = {"practice": {"version": None}}                     # always there: null when no practice version
    for live_status, want in ((lambda: on, {**on, **no_practice}),
                              (lambda: 1 / 0, {"on": False, "text": "unknown", "ideas": 0, **no_practice})):  # broken
        srv = make_server(db, 0, clock=lambda: NOW, live_status=live_status)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            code, _, st = get(f"http://127.0.0.1:{srv.server_address[1]}/api/status")
            assert code == 200 and st["live"] == want and st["running"] is True
        finally:
            srv.shutdown()
    srv, base = serve(db)                                             # no live part given: no "live" key
    try:
        assert "live" not in get(f"{base}/api/status")[2]
    finally:
        srv.shutdown()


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



def mint(tag):
    return (tag + "1" * 44)[:44]


def running_fixture():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    s = Store(pathlib.Path(d.name))
    rows = {"A": {}, "B": {}, "C": {}, "D": {}, "E": {"instant": 1}, "F": {"dead": 1},
            "G": {"created": NOW - 30 * 3600}, "H": {}, "J": {}, "Q": {"last_h1": 3, "peak_m5": 4}}
    for tag, extra in rows.items():
        s.add_coin({"mint": mint(tag), "created": NOW - 3600, "symbol": tag, "name": f"coin {tag}",
                    "last_h1": 400, "peak_m5": 90, **extra})
    s.close()
    return d, pathlib.Path(d.name) / "tracker.db"


def pair(tag, mc, vol_h1, ch_h1, ch_m5=5.0, dex="pumpfun"):  # noqa: E302
    return {"baseToken": {"address": mint(tag)}, "dexId": dex, "marketCap": mc, "fdv": mc,
            "volume": {"h1": vol_h1}, "priceChange": {"h1": ch_h1, "m5": ch_m5}}


PAIRS = [pair("A", 48200, 5000, 312), pair("B", 3000, 9000, 900), pair("C", 20000, 1000, 50), pair("D", 15000, 3000, 120),
         pair("E", 90000, 90000, 999), pair("F", 90000, 90000, 999), pair("G", 90000, 90000, 999), pair("H", 30000, 8000, -40),
         pair("J", 97_000_000, 270_000, 2)]                       # a big coin barely moving: not "running"


def test_running_candidates_skip_instant_dead_old_quiet():
    d, db = running_fixture()
    got = {c["symbol"] for c in running_candidates(db, NOW)}
    assert got == {"A", "B", "C", "D", "H", "J"}


def test_running_ranks_by_1h_rise_with_minimums():
    d, db = running_fixture()
    ranked = rank_running(running_candidates(db, NOW), PAIRS, NOW)
    assert [c["symbol"] for c in ranked] == ["A", "D"]           # B too small, C little volume, H falling, J only +2%
    a = ranked[0]
    assert (a["mint"], a["mc"], a["change_h1"], a["change_m5"], a["vol_h1"], a["age_min"]) == (mint("A"), 48200, 312, 5.0, 5000, 60.0)


def test_running_cache_reuses_for_60s_and_batches_of_30():
    d, db = running_fixture()
    calls = []
    def fetch(mints):
        calls.append(len(mints))
        return PAIRS
    t = [NOW]
    cache = RunningCache(fetch, clock=lambda: t[0])
    first = cache.get(db)
    assert [c["symbol"] for c in first["coins"]] == ["A", "D"] and calls == [6]
    t[0] += 30; cache.get(db)
    assert calls == [6]                                           # reused within 60 s
    t[0] += 31; cache.get(db)
    assert calls == [6, 6]


def test_running_batches_large_candidate_lists():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    s = Store(pathlib.Path(d.name))
    for i in range(45):
        s.add_coin({"mint": mint(f"M{i:02d}"), "created": NOW - 600, "last_h1": 100 + i})
    s.close()
    calls = []
    RunningCache(lambda ms: calls.append(len(ms)) or [], clock=lambda: NOW).get(pathlib.Path(d.name) / "tracker.db")
    assert calls == [30, 15]


def test_running_prices_unavailable():
    d, db = running_fixture()
    t = [NOW]
    answers = [PAIRS, None]
    cache = RunningCache(lambda ms: answers[0], clock=lambda: t[0])
    assert RunningCache(lambda ms: None, clock=lambda: NOW).get(db) == {"updated": None, "now": NOW, "coins": [],
                                                                       "error": "prices unavailable right now"}
    good = cache.get(db)
    answers.pop(0); t[0] += 120
    again = cache.get(db)                                         # keep the last good list, marked stale
    assert again["coins"] == good["coins"] and again["stale"] is True


def test_running_endpoint():
    d, db = running_fixture()
    srv = make_server(db, 0, clock=lambda: NOW, running=RunningCache(lambda ms: PAIRS, clock=lambda: NOW))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}/api/running"
        assert get(url)[0] == 403              # without the extension's header (a web page can't add it without a preflight)
        req = urllib.request.Request(url, headers={"X-Runner-Tracker": "1"})
        with urllib.request.urlopen(req, timeout=5) as r:
            body = json.loads(r.read())
        assert [c["symbol"] for c in body["coins"]] == ["A", "D"] and body["now"] == NOW
    finally:
        srv.shutdown(); srv.server_close()



def test_failure_is_remembered_for_a_minute():
    d, db = running_fixture()
    calls = []
    t = [NOW]
    cache = RunningCache(lambda ms: calls.append(1) or None, clock=lambda: t[0])
    for _ in range(5):
        assert cache.get(db)["error"] == "prices unavailable right now"
    assert len(calls) == 1                                        # not one DexScreener call per pop-up open
    t[0] += 61; cache.get(db)
    assert len(calls) == 2


def test_stale_list_has_an_age_limit():
    d, db = running_fixture()
    t = [NOW]
    answers = [PAIRS]
    cache = RunningCache(lambda ms: answers[0], clock=lambda: t[0])
    cache.get(db)
    answers[0] = None
    t[0] += 300
    r = cache.get(db)
    assert r["stale"] is True and r["updated"] == NOW and r["now"] == NOW + 300
    t[0] += 600                                                   # now 15 min old: don't show it as "running now"
    assert cache.get(db)["error"] == "prices unavailable right now"


def test_second_batch_failing_keeps_nothing_half_done():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    s = Store(pathlib.Path(d.name))
    for i in range(45):
        s.add_coin({"mint": mint(f"M{i:02d}"), "created": NOW - 600, "last_h1": 100 + i})
    s.close()
    answers = iter([[], None])
    r = RunningCache(lambda ms: next(answers), clock=lambda: NOW).get(pathlib.Path(d.name) / "tracker.db")
    assert r["error"] == "prices unavailable right now"


class _Resp:
    status_code, headers = 200, {}
    def __init__(self, data): self._data = data
    def json(self): return self._data


class _Dex:
    """Stands in for DexScreener: answers every batch, counts the calls that actually went out."""
    def __init__(self): self.calls = 0
    def get(self, url, params=None, timeout=None):
        self.calls += 1
        return _Resp([pair("A", 48200, 5000, 312)] if mint("A") in url else [])


class _Clock:
    def __init__(self): self.t = NOW
    def now(self): return self.t
    def sleep(self, s): self.t += s


def _starved(allowance):
    """The tracker's DexScreener bucket after the snapshotter has used every token it could for 2 minutes."""
    from tracker.config import DEX_BURST, DEX_LIST_BURST, DEX_LIST_PER_MIN, DEX_PER_MIN
    from tracker.limiter import TokenBucket
    c = _Clock()
    extra = {"on_demand_per_min": DEX_LIST_PER_MIN, "on_demand_burst": DEX_LIST_BURST} if allowance else {}
    b = TokenBucket(DEX_PER_MIN, DEX_BURST, clock=c.now, sleep=c.sleep, **extra)
    while c.t < NOW + 120:
        b.wait()                                                  # a snapshot batch took the token
    return b, c


def _many_candidates():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    s = Store(pathlib.Path(d.name))
    s.add_coin({"mint": mint("A"), "created": NOW - 3600, "symbol": "A", "last_h1": 400})
    for i in range(44):                                           # 45 candidates: the list needs 2 DexScreener calls
        s.add_coin({"mint": mint(f"M{i:02d}"), "created": NOW - 600, "last_h1": 100 + i})
    s.close()
    return d, pathlib.Path(d.name) / "tracker.db"


def test_running_refreshes_while_snapshots_use_the_whole_budget():
    from tracker.api import dex_fetcher
    from tracker.http import Http
    d, db = _many_candidates()
    b, c = _starved(allowance=True)
    dex = _Dex()
    cache = RunningCache(dex_fetcher(Http({"api.dexscreener.com": b}, session=dex, log=lambda *a: None)), clock=c.now)
    r = cache.get(db)
    assert "error" not in r and [x["symbol"] for x in r["coins"]] == ["A"] and r["updated"] == c.t
    assert dex.calls == 2 and cache.stats == {"ok": 1, "failed": 0}       # both batches went out, nothing half done
    for _ in range(5):                                            # an hour of the snapshotter busy, a refresh a minute
        while c.t < r["updated"] + 61:
            b.wait()
        r = cache.get(db)
        assert "error" not in r and "stale" not in r and r["updated"] == c.t
    assert cache.stats == {"ok": 6, "failed": 0}


def test_without_its_allowance_the_list_starves():
    from tracker.api import dex_fetcher
    from tracker.http import Http
    d, db = _many_candidates()
    b, c = _starved(allowance=False)                              # how it was before 17 Oct
    dex = _Dex()
    cache = RunningCache(dex_fetcher(Http({"api.dexscreener.com": b}, session=dex, log=lambda *a: None)), clock=c.now)
    assert cache.get(db)["error"] == "prices unavailable right now"
    assert dex.calls == 0 and cache.stats == {"ok": 0, "failed": 1}       # no token: nothing was even sent


def test_candidates_include_fresh_busy_coins():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    s = Store(pathlib.Path(d.name))
    for i in range(70):                                           # 70 coins with lots of old activity
        s.add_coin({"mint": mint(f"O{i:02d}"), "created": NOW - 5 * 3600, "last_h1": 1000 + i, "last_snap": NOW - 7200})
    s.add_coin({"mint": mint("FRESH"), "created": NOW - 600, "last_h1": 40, "last_m5": 300, "last_snap": NOW - 120})
    s.close()
    got = [c["mint"] for c in running_candidates(pathlib.Path(d.name) / "tracker.db", NOW)]
    assert len(got) == 60 and mint("FRESH") in got


def test_bad_numbers_and_items_are_skipped():
    d, db = running_fixture()
    bad = [pair("A", float("nan"), 5000, 312), pair("D", 15000, 3000, float("nan")), "junk", None,
           {"baseToken": None}, pair("C", 20000, 9000, 80)]
    ranked = rank_running(running_candidates(db, NOW), bad, NOW)
    assert [c["symbol"] for c in ranked] == ["C"]
    json.dumps(ranked, allow_nan=False)                           # valid JSON for the browser


def test_prefers_the_pumpswap_pair_after_graduation():
    d, db = running_fixture()
    both = [pair("A", 48200, 9000, 500, dex="pumpfun"), pair("A", 52000, 4000, 40, dex="pumpswap")]
    ranked = rank_running(running_candidates(db, NOW), both, NOW)
    assert ranked[0]["change_h1"] == 40 and ranked[0]["mc"] == 52000


if __name__ == "__main__": run(globals())
