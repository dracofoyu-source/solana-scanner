import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import contextlib
import importlib.util
import io
import json
import tempfile
from tests._t import run
from tracker.store import Store
from tracker.tradefeed import DayFiles

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("helius_compare", ROOT / "tools" / "helius_compare.py")
hc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hc)

T = 1792372570.0
A, B, Q, I = "COINAAAApump", "COINBBBBpump", "COINQUIETpump", "COINCUTpump"


def world():
    """A tracker folder (its trades day file + wallet list) and a collector folder for the same coins."""
    d = pathlib.Path(tempfile.mkdtemp())
    tracker = Store(d / "v1", clock=lambda: T)
    w1, w2, w3, w4 = tracker.wallet_ids(["W1", "W2", "W3", "W4"])
    p = 1e-7
    down = [[int(T), w1, "b", 1.0, 1e7, p, "c", 1],          # before the stream started (a same-block sniper)
            [int(T) + 3, w2, "b", 0.5, 5e6, p, "c", 2],      # within 5 s of the window's start: not judged
            [int(T) + 20, w3, "b", 0.2, 2e6, p, "c", 3],     # streamed with SOL 0.05% off: a match
            [int(T) + 30, w4, "s", 0.3, 3e6, p, "c", 4],     # streamed with SOL 3% off: missed
            [int(T) + 40, w1, "s", 0.1, 1e6, p, "c", 5],     # streamed exactly: a match
            [int(T) + 50, w2, "b", 0.1, 1e6, p, "a", 6],     # PumpSwap: not judged here
            [int(T) + 230, w3, "b", 0.4, 4e6, p, "c", 7],    # in the reconnect gap: not judged
            [int(T) + 700, w3, "b", 0.4, 4e6, p, "c", 8]]    # after the download: not looked at
    tracker.append("trades", {"mint": A, "age": 10.0, "fetched": T + 640, "pages": 1, "complete": True,
                              "why": "busy", "new": down}, T + 640)
    tracker.append("trades", {"mint": I, "age": 10.0, "fetched": T + 640, "pages": 40, "complete": False,
                              "why": "busy", "new": down[:2]}, T + 640)
    tracker.flush()
    h = d / "helius-test"
    f = DayFiles(h)
    for m in (A, Q, I):
        f.append("windows", {"mint": m, "created": T, "from": T + 2, "to": T + 200, "end": "drop"}, T + 200)
        f.append("windows", {"mint": m, "created": T, "from": T + 260, "to": T + 600, "end": "done"}, T + 600)
    live = [[int(T) + 20, "W3", "b", 0.2001, 2e6, p, "c", 1], [int(T) + 30, "W4", "s", 0.309, 3e6, p, "c", 2],
            [int(T) + 40, "W1", "s", 0.1, 1e6, p * 1.0001, "c", 3]]
    for x in live:
        f.append("livetrades", {"mint": A, "seen": x[0] + 1.5, "slot": 1, "sig": "s", "new": [x]}, x[0] + 2)
    f.append("livetrades", {"mint": Q, "seen": T + 12.5, "slot": 1, "sig": "q",
                            "new": [[int(T) + 10, "W9", "b", 1.0, 1e7, p, "c", 1]]}, T + 13)
    f.flush()
    stats = [{"t": T, "run": T, "up_s": 0, "coins": 1, "credits_run": 0, "bytes": 0},
             {"t": T + 1800, "run": T, "up_s": 1800, "coins": 400, "credits_run": 3000, "bytes": 150e6},
             {"t": T + 3600, "run": T, "up_s": 3600, "coins": 900, "credits_run": 7000, "bytes": 350e6,
              "reconnects": 1, "bad": 0, "trades": 4}]
    (h / "stats.jsonl").write_text("\n".join(json.dumps(r) for r in stats) + "\nbroken line\n", encoding="utf-8")
    (h / "usage.json").write_text(json.dumps({"months": {"2026-10": {"bytes": 350e6, "calls": 2}}}), encoding="utf-8")
    return d


def test_matches_downloaded_trades_inside_the_streamed_minutes():
    d = world()
    res = hc.analyze(d / "helius-test", d / "v1")
    t = res["total"]
    assert (t["coins"], t["no_download"], t["incomplete"]) == (1, 1, 1)
    assert (t["judged"], t["matched"], t["missed"], t["extra"]) == (3, 2, 1, 1)
    assert (t["before"], t["edge_or_gap"], t["pumpswap"]) == (1, 2, 1) and t["price_same"] == 2
    assert res["streamed_coins"] == 3 and res["streamed_trades"] == 4
    assert res["lag"]["median"] == 1.5 and res["lag"]["p99"] == 2.5
    assert t["start_delay_n"] == 1 and t["start_delay_sum"] == 2
    cost = res["cost"]
    assert cost["runs"] == 1 and cost["hours"] == 1 and cost["per_day"] == 168000 and cost["coins"] == 900
    text = hc.report(res)
    assert "2 of 3 downloaded trades" in text and "66.67%" in text and "BELOW the 99% goal" in text
    assert "168,000 credits a day" in text and "504% of the free plan" in text and "50% of Developer" in text
    assert "Before the stream started: 1 trades" in text and "2026-10 7,002 credits" in text
    assert "Worst coins: COINAAAA.. 67% of 3" in text


def test_repeated_same_size_trades_pair_up_by_time():
    down = [[100, "W", "b", 0.5, 1, 1e-7, "c", 1], [160, "W", "b", 0.5, 1, 1e-7, "c", 2]]
    live = [([161, "W", "b", 0.5, 1, 1e-7, "c", 2], 162), ([100, "W", "b", 0.5, 1, 1e-7, "c", 1], 101)]
    c = hc.match_coin(down, live, [(0, 1000)])
    assert c["matched"] == 2 and c["missed"] == 0 and c["extra"] == 0
    c = hc.match_coin(down + [[170, "W", "s", 0.5, 1, 1e-7, "c", 3]], live, [(0, 1000)])
    assert c["missed"] == 1                                # the side must agree too
    assert hc._same(0, 0) and hc._same(1.0, 1.0009) and not hc._same(1.0, 1.002)


def test_nothing_to_compare_yet_and_the_command():
    d = pathlib.Path(tempfile.mkdtemp())
    Store(d / "v1", clock=lambda: T).close()
    text = hc.report(hc.analyze(d / "helius-test", d / "v1"))
    assert "nothing to compare yet" in text
    w = world()
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert hc.main(["--helius", str(w / "helius-test"), "--tracker", str(w / "v1"), "--save"]) == 0
    assert "66.67%" in out.getvalue() and list((w / "helius-test").glob("report-*.txt"))
    with contextlib.redirect_stdout(io.StringIO()):
        hc.main(["--helius", str(w / "helius-test"), "--tracker", str(w / "v1"), "--from", "2030-01-01"])
    assert hc._days("2026-10-18", "2026-10-20") == {"2026-10-18", "2026-10-19", "2026-10-20"}
    assert hc._days(None, None) is None


run(globals())
