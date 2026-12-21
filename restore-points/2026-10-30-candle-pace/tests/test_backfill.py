"""tools/backfill.py: the 10/60-minute trade downloads lost to pump.fun's 410 (28-29 Oct), written as the live ones would
have been, into their own .backfill day files, and the coins handed back to the live 24 h grading."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import gzip
import json
import tempfile
from tests._t import run
from tools import backfill as B
from tracker.config import GRADE5M_AGE_H

C = 1793100000.0                          # launch (28 Oct 2026, UTC)
BLOCK0 = 462_000_000


def tr(i, ts, wallet="W", side="buy"):
    """Website-API trade number i (one per block) at second ts."""
    return {"ordinalKey": f"{BLOCK0 + i}-0-0-{int(ts * 1000)}", "blockId": str(BLOCK0 + i), "txIndex": 0, "eventIndex": 0,
            "blockTimeMs": int(ts * 1000), "legIndex": 0, "side": side, "kind": "swap", "venue": "pump",
            "trader": {"address": wallet}, "baseAmount": {"raw": "1000000000", "decimals": 6},
            "quoteAmount": {"raw": "500000000", "decimals": 9},
            "quote": {"id": "11111111111111111111111111111111", "decimals": 9}, "priceQuote": "0.00000003"}


class OldestFirst:
    """The website API's `after=0-0-0-0` list over these trades, `per` a page, cursor = the next index."""
    def __init__(self, trades, per=100): self.trades, self.per, self.calls = trades, per, []
    def get_json(self, url, params=None, timeout=20):
        self.calls.append(dict(params))
        i = 0 if "after" in params else int(params["cursor"])
        page = self.trades[i:i + self.per]
        nxt = str(i + self.per) if i + self.per < len(self.trades) else None
        return 200, {"trades": page, "cursor": nxt, "source": "indexed"}


def mk():
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    s = B.BackfillStore(pathlib.Path(d.name), clock=lambda: C + 40 * 3600)
    return d, s


def snapshot(d, mint, age, m5):
    p = pathlib.Path(d.name) / "snapshots"
    p.mkdir(exist_ok=True)
    line = json.dumps({"mint": mint, "age": float(age), "ts": C + 60 * age,
                       "pairs": [{"tx": {"m5": {"buys": m5, "sells": 0}}}]}, separators=(",", ":"))
    with gzip.open(p / f"{B._day(C)}.jsonl.gz", "at", encoding="utf-8") as f:
        f.write(line + "\n")


def records_of(d):
    out = []
    for p in sorted((pathlib.Path(d.name) / "trades").glob("*.gz")):
        out += [(p.name, json.loads(x)) for x in gzip.open(p, "rt", encoding="utf-8")]
    return out


def test_busy_coin_gets_both_downloads_as_live():
    d, s = mk()
    s.add_coin({"mint": "m", "created": C})
    s.update_coin("m", m5_at10=40, peak_at10=40, last_m5=0)
    snapshot(d, "m", 60, 35)                                    # still busy at 60 minutes: the live top-up ran
    trades = [tr(i, C + 5 + 10 * i) for i in range(400)]        # one every 10 s from launch to ~67 min
    h = OldestFirst(trades)
    res = B.run_trades(s, h, C - 60, C + 60, apply=True, say=lambda *a: None)
    assert res["done"] == 1 and h.calls[0] == {"limit": 100, "after": "0-0-0-0"}
    recs = records_of(d)
    assert [n for n, _ in recs] == [f"{B._day(C)}.backfill.jsonl.gz"] * 2      # never the tracker's own day file
    (_, a), (_, b) = recs
    cut10, cut60 = C + 640, C + 3640
    assert (a["age"], a["fetched"], a["why"], a["complete"]) == (10, cut10, "busy", True)
    assert [r[0] for r in a["new"]] == [int(C + 5 + 10 * i) for i in range(64)]        # every trade up to cut10
    assert (b["age"], b["fetched"], b["why"]) == (60, cut60, "busy")
    assert [r[0] for r in b["new"]] == [int(C + 5 + 10 * i) for i in range(64, 364)]   # after A, up to cut60
    assert a["backfill"] and a["src"] == "fe-v3" and list(a)[:7] == ["mint", "age", "fetched", "pages", "complete",
                                                                     "why", "new"]
    c = s.coin("m")
    assert (c["trade_fetches"], c["trades_saved"]) == (2, 364) and c["last_slot"] == (BLOCK0 + 363) * 10**6
    assert len(h.calls) == 4                                    # stopped at the first page past cut60
    s.close()


def test_live_rules_decide_what_is_filled_in():
    d, s = mk()
    s.add_coin({"mint": "quiet", "created": C})
    s.update_coin("quiet", m5_at10=3, peak_at10=5)              # not busy at 10, not at 60: no download then
    s.add_coin({"mint": "inst", "created": C + 1})
    s.update_coin("inst", m5_at10=400, instant=1)               # copycat instant coin: never
    s.add_coin({"mint": "late_grad", "created": C + 2})
    s.update_coin("late_grad", m5_at10=3, peak_at10=3, migrated=C + 2 + 7200)   # graduated after 60 min: no reason
    s.add_coin({"mint": "dead60", "created": C + 3})
    s.update_coin("dead60", m5_at10=50, peak_at10=50)          # busy at 10, quiet at 60 (no snapshot = 0)
    h = OldestFirst([tr(i, C + 5 + 10 * i) for i in range(100)])
    res = B.run_trades(s, h, C - 60, C + 60, apply=False, say=lambda *a: None)
    assert res == {"todo": 1} and h.calls == []                 # dry run: only dead60, and nothing fetched
    B.run_trades(s, h, C - 60, C + 60, apply=True, say=lambda *a: None)
    recs = records_of(d)
    assert [(r["mint"], r["age"]) for _, r in recs] == [("dead60", 10)]
    s.close()


def test_already_saved_downloads_are_left_alone():
    d, s = mk()
    s.add_coin({"mint": "m", "created": C})
    s.update_coin("m", m5_at10=40, peak_at10=40, last_slot=(BLOCK0 + 63) * 10**6, trade_fetches=1, trades_saved=64)
    p = pathlib.Path(d.name) / "trades"
    p.mkdir()
    with gzip.open(p / f"{B._day(C)}.jsonl.gz", "wt", encoding="utf-8") as f:   # the live 10-minute grab got through
        f.write(json.dumps({"mint": "m", "age": 10.0, "fetched": C + 650, "new": []}, separators=(",", ":")) + "\n")
    snapshot(d, "m", 60, 35)
    B.run_trades(s, OldestFirst([tr(i, C + 5 + 10 * i) for i in range(400)]), C - 60, C + 60, apply=True,
                 say=lambda *a: None)
    got = [r for n, r in records_of(d) if n.endswith(".backfill.jsonl.gz")]
    assert [r["age"] for r in got] == [60] and got[0]["new"][0][7] == (BLOCK0 + 64) * 10**6   # after the live grab
    assert s.coin("m")["trade_fetches"] == 2
    s.close()


def test_odd_page_saves_nothing_and_can_be_retried():
    class Odd(OldestFirst):
        def get_json(self, url, params=None, timeout=20):
            st, dd = super().get_json(url, params)
            return (503, None) if len(self.calls) == 2 else (st, dd)
    d, s = mk()
    s.add_coin({"mint": "m", "created": C})
    s.update_coin("m", m5_at10=40, peak_at10=40)
    res = B.run_trades(s, Odd([tr(i, C + 5 + 3 * i) for i in range(400)]), C - 60, C + 60, apply=True,
                       say=lambda *a: None)
    assert res["failed"] == 1 and records_of(d) == [] and (s.coin("m")["trades_saved"] or 0) == 0
    s.close()


def test_first_grab_cap_keeps_the_newest_like_live():
    from tracker.config import TRADE_MAX_PAGES_FIRST
    d, s = mk()
    s.add_coin({"mint": "m", "created": C})
    s.update_coin("m", m5_at10=500, peak_at10=500)
    n = TRADE_MAX_PAGES_FIRST * 100 + 50                       # more trades by 10 min than the live grab could take
    trades = [tr(i, C + 1 + i * 600 / n) for i in range(n)] + [tr(n, C + 700)]
    B.run_trades(s, OldestFirst(trades), C - 60, C + 60, apply=True, say=lambda *a: None)
    (_, a), = records_of(d)
    assert len(a["new"]) == TRADE_MAX_PAGES_FIRST * 100 and a["complete"] is False
    assert a["new"][0][7] == (BLOCK0 + 50) * 10**6              # the oldest 50 left out, as the live grab would
    s.close()


def test_rearm_hands_settled_candidates_back_to_the_24h_grading():
    d, s = mk()
    now = s.clock()
    age = GRADE5M_AGE_H * 60
    s.add_coin({"mint": "settled", "created": C, "trades_saved": 5})          # skipped at 25.5 h: no trades then
    s.schedule("settled", "grade5m", age, C + GRADE5M_AGE_H * 3600)
    s.finish("settled", "grade5m", age, 3)
    s.add_coin({"mint": "pruned", "created": C, "trades_saved": 5})           # its row already pruned
    s.add_coin({"mint": "pending", "created": C, "trades_saved": 5})          # the live job will run it anyway
    s.schedule("pending", "grade5m", age, C + GRADE5M_AGE_H * 3600)
    s.add_coin({"mint": "quiet", "created": C})                               # not a candidate
    s.add_coin({"mint": "young", "created": now - 3600, "trades_saved": 5})   # not 25.5 h old yet
    assert B.run_rearm(s, C - 60, now, apply=False, say=lambda *a: None) == 2
    assert B.run_rearm(s, C - 60, now, apply=True, say=lambda *a: None) == 2
    for m in ("settled", "pruned"):
        assert tuple(s.db.execute("SELECT state, due FROM checkpoints WHERE mint=?", (m,)).fetchone()) == (0, now)
    s.close()


def test_first_record_without_the_launch_block_is_not_complete():
    d, s = mk()
    s.add_coin({"mint": "m", "created": C})
    s.update_coin("m", m5_at10=40, peak_at10=40, initial_buy=1000.0)       # the creator bought 1,000 tokens at launch
    snapshot(d, "m", 60, 35)
    trades = [tr(i, C + 5 + 10 * i) for i in range(400)]                  # 1,000 tokens each: the launch buy is there
    B.run_trades(s, OldestFirst(trades), C - 60, C + 60, apply=True, say=lambda *a: None)
    (_, a), (_, b) = records_of(d)
    assert a["complete"] is True and b["complete"] is True and "launch_missing" not in a
    d, s = mk()
    s.add_coin({"mint": "m", "created": C})
    s.update_coin("m", m5_at10=40, peak_at10=40, initial_buy=777.0)        # its launch buy isn't in the list
    B.run_trades(s, OldestFirst(trades[:100]), C - 60, C + 60, apply=True, say=lambda *a: None)
    (_, a), = records_of(d)
    assert a["complete"] is False and a["launch_missing"] is True and len(a["new"]) == 64
    s.close()


if __name__ == "__main__": run(globals())
