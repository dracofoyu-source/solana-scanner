import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import gzip
import json
import tempfile
from tests._t import run
from tracker.store import Store
from tracker.trades import fetch_new_trades, fetch_reason, gate, in_sample, program_code, save_trades, slot_key, trade_job


def tr(slot, wallet="W", side="buy", ts=1792030000):
    return {"slotIndexId": f"{slot:018d}0000", "timestamp": f"2026-10-15T01:{slot % 60:02d}:00.000Z", "userAddress": wallet,
            "type": side, "amountSol": "0.5", "baseAmount": "1000.0", "priceSol": "0.0000000280", "program": "pump"}


class PagedHttp:
    """pages: list of (trades newest-first, hasMore)."""
    def __init__(self, pages): self.pages, self.calls = pages, []
    def get_json(self, url, params=None, timeout=20):
        self.calls.append(params)
        i = len(self.calls) - 1
        trades, more = self.pages[i]
        return 200, {"trades": trades, "pagination": {"nextCursor": f"cur{i + 1}", "hasMore": more}}


def coin(**kw):
    base = {"last_m5": 0, "migrated": None, "instant": 0, "trade_fetches": 0}
    return {**base, **kw}


def mk(**kw):
    d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    s = Store(pathlib.Path(d.name), **kw)
    s.add_coin({"mint": "m", "created": 1792029000.0})
    return d, s


def test_gate_cases():
    assert gate(coin(last_m5=40)) is True
    assert gate(coin(last_m5=3)) is False
    assert gate(coin(migrated=5.0)) is True
    assert gate(coin(migrated=5.0, instant=1)) is False
    assert gate(coin(trade_fetches=1, last_m5=1)) is False         # no "tracked" re-fetch any more
    assert gate(coin(last_m5=None)) is False


def test_fetch_stops_at_last_slot():
    h = PagedHttp([([tr(s) for s in range(10, 5, -1)], True), ([tr(s) for s in range(5, 0, -1)], True)])
    trades, complete, pages = fetch_new_trades(h, "m", 3)
    assert [slot_key(t["slotIndexId"]) for t in trades] == [4, 5, 6, 7, 8, 9, 10]
    assert complete is True and pages == 2
    assert h.calls[0]["cursor"] == "0" and h.calls[1]["cursor"] == "cur1"


def test_fetch_all_when_no_last_slot():
    h = PagedHttp([([tr(s) for s in range(3, 0, -1)], False)])
    trades, complete, pages = fetch_new_trades(h, "m", None)
    assert len(trades) == 3 and complete is True and pages == 1


def test_fetch_cap_marks_incomplete():
    h = PagedHttp([([tr(s) for s in range(10, 5, -1)], True)])
    trades, complete, pages = fetch_new_trades(h, "m", None, max_pages=1)
    assert complete is False and pages == 1 and len(trades) == 5


def test_fetch_error_page_incomplete():
    class Bad:
        def get_json(self, url, params=None, timeout=20): return 0, None
    assert fetch_new_trades(Bad(), "m", None) == ([], False, 1)


class RawHttp:
    """answers: list of (status, body) returned in order."""
    def __init__(self, answers): self.answers, self.calls = list(answers), []
    def get_json(self, url, params=None, timeout=20):
        self.calls.append(params)
        return self.answers.pop(0)


def page(slots, more, cursor="c1"):
    return 200, {"trades": [tr(s) for s in slots], "pagination": {"nextCursor": cursor, "hasMore": more}}


def test_odd_pages_never_count_as_complete():   # practice-trader review 16 Oct: a hole must not look complete
    first = page(range(10, 5, -1), True)
    odd = {"empty page that says there is more": (200, {"trades": [], "pagination": {"hasMore": True, "nextCursor": "c2"}}),
           "error body": (200, {"error": "internal"}),
           "no pagination": (200, {"trades": [tr(5)]}),
           "more but no cursor": (200, {"trades": [tr(5)], "pagination": {"hasMore": True}}),
           "trades not a list": (200, {"trades": "x", "pagination": {"hasMore": False}})}
    for name, bad in odd.items():
        trades, complete, pages = fetch_new_trades(RawHttp([first, bad]), "m", None)
        assert complete is False and pages == 2, name
    trades, complete, _ = fetch_new_trades(RawHttp([(200, {"error": "x"})]), "m", None)
    assert complete is False and trades == []


def test_trade_without_slot_or_time_is_a_bad_page():   # a key of 0 would stop the grab early, as if caught up
    no_slot = dict(tr(4)); no_slot.pop("slotIndexId")
    no_time = dict(tr(4)); no_time["timestamp"] = "yesterday"
    for bad in (no_slot, no_time):
        ans = (200, {"trades": [tr(9), bad], "pagination": {"hasMore": False}})
        trades, complete, pages = fetch_new_trades(RawHttp([ans]), "m", 2)
        assert complete is False and pages == 1


def test_quiet_coin_page_is_complete():         # nothing new since the last grab: the answer starts at the known trade
    trades, complete, pages = fetch_new_trades(RawHttp([page([7, 6], False)]), "m", 7)
    assert trades == [] and complete is True and pages == 1


def test_cut_short_answers_never_complete():    # pump.fun lists the whole history: these shapes mean a cut-short reply
    empty = (200, {"trades": [], "pagination": {"hasMore": False}})
    assert fetch_new_trades(RawHttp([empty]), "m", 7)[1] is False          # a top-up that never reached slot 7
    assert fetch_new_trades(RawHttp([empty]), "m", None)[1] is False       # an empty first grab of a busy coin
    assert fetch_new_trades(RawHttp([page([12, 11], False)]), "m", 7)[1] is False


def test_known_trade_found_before_other_checks():
    no_slot = dict(tr(3)); no_slot.pop("slotIndexId")
    ans = (200, {"trades": [tr(12), tr(9), no_slot], "pagination": {"hasMore": True}})
    trades, complete, pages = fetch_new_trades(RawHttp([ans]), "m", 9)
    assert complete is True and [slot_key(t["slotIndexId"]) for t in trades] == [12]


def test_save_trades_updates_coin():
    d, s = mk(clock=lambda: 1792030000.0)
    rows = [tr(7, "A"), tr(8, "B", "sell"), tr(9, "A")]
    assert save_trades(s, "m", 2, rows, True, 1, 1792030000.0) == 3
    c = s.coin("m")
    assert (c["last_slot"], c["trades_saved"], c["trade_fetches"]) == (9, 3, 1)
    s.flush()
    f = next((pathlib.Path(d.name) / "trades").glob("*.jsonl.gz"))
    row = json.loads(gzip.open(f, "rt", encoding="utf-8").readline())
    w = [t[1] for t in row["new"]]
    assert w[0] == w[2] != w[1]
    assert row["new"][1][2] == "s" and row["new"][0][6] == "c" and row["new"][0][7] == 7
    s.close()


def test_trade_job_low_disk():
    d, s = mk(disk_free_gb=lambda: 4.0)
    s.update_coin("m", last_m5=50)
    s.schedule("m", "trades", 10, 1.0)
    h = PagedHttp([])
    trade_job(s, h, "m", 10)
    assert h.calls == []
    assert s.db.execute("SELECT state FROM checkpoints").fetchone()[0] == 4
    s.append("events", {"still": "ok"}); s.flush()
    assert list((pathlib.Path(d.name) / "events").glob("*.jsonl.gz"))
    s.close()


def test_trade_job_gate_skips_quiet_coin():
    d, s = mk()
    s.update_coin("m", last_m5=2)
    s.schedule("m", "trades", 10, 1.0)
    trade_job(s, PagedHttp([]), "m", 10)
    assert s.db.execute("SELECT state FROM checkpoints").fetchone()[0] == 3
    s.close()



def test_trade_job_error_midway_saves_nothing():
    class HalfBad:
        def __init__(self): self.n = 0
        def get_json(self, url, params=None, timeout=20):
            self.n += 1
            if self.n == 1:
                return 200, {"trades": [tr(s) for s in range(10, 5, -1)], "pagination": {"nextCursor": "c1", "hasMore": True}}
            return 0, None
    d, s = mk(clock=lambda: 5000.0)
    s.update_coin("m", last_m5=50, last_slot=2)
    s.schedule("m", "trades", 10, 1.0, deadline=6000.0)
    trade_job(s, HalfBad(), "m", 10)
    c = s.coin("m")
    assert c["last_slot"] == 2 and c["trades_saved"] == 0      # nothing lost: the retry starts from slot 2
    assert tuple(s.db.execute("SELECT state, due FROM checkpoints").fetchone()) == (0, 5060.0)   # retried in 60 s
    s.close()



def test_slot_key_handles_both_id_formats():
    assert slot_key("0004572166510008620000") == 457216651000862            # 22 digits
    assert slot_key("00045695242800069100030304") == 456952428000691        # 26 digits: too big for SQLite as a whole
    assert slot_key("00045695242800069100030304") < slot_key("0004572166510008620000")


def test_save_trades_with_26_digit_ids():
    d, s = mk()
    t = {**tr(1), "slotIndexId": "00045695242800069100030304"}
    assert save_trades(s, "m", 2, [t], True, 1, 1792030000.0) == 1        # no OverflowError
    assert s.coin("m")["last_slot"] == 456952428000691
    s.close()


def test_program_codes():
    assert [program_code(p) for p in ("pump", "pump_amm", "pump-amm", "other")] == ["c", "a", "a", "other"]



def test_gate_threshold_is_30():
    assert gate(coin(last_m5=29)) is False and gate(coin(last_m5=30)) is True



def test_fetch_reason_at_10_min():
    inside = next(f"s{i}" for i in range(1000) if in_sample(f"s{i}"))
    outside = next(f"s{i}" for i in range(1000) if not in_sample(f"s{i}"))
    assert fetch_reason(coin(mint="x", last_m5=40), 10) == "busy"
    assert fetch_reason(coin(mint="x", migrated=5.0), 10) == "graduated"
    assert fetch_reason(coin(mint="x", last_m5=400, instant=1, migrated=1.0), 10) is None   # copycat instant coins
    assert fetch_reason(coin(mint=inside, peak_m5=60, last_m5=4), 10) == "sample"      # busy earlier, quiet now
    assert fetch_reason(coin(mint=outside, peak_m5=60, last_m5=4), 10) is None
    assert fetch_reason(coin(mint=inside, peak_m5=12, last_m5=4), 10) is None          # never busy: not a fake start
    assert fetch_reason(coin(mint="x", last_m5=3), 10) is None


def test_fetch_reason_at_60_min():
    inside = next(f"s{i}" for i in range(1000) if in_sample(f"s{i}"))
    assert fetch_reason(coin(mint="x", last_m5=40, trade_fetches=1), 60) == "busy"     # still busy: top-up
    assert fetch_reason(coin(mint="x", migrated=5.0, last_m5=3), 60) == "graduated"
    assert fetch_reason(coin(mint="x", migrated=5.0, last_m5=0), 60) is None           # graduated but dead
    assert fetch_reason(coin(mint="x", trade_fetches=1, last_m5=5), 60) is None        # quieter: no top-up
    assert fetch_reason(coin(mint=inside, peak_m5=60, last_m5=4), 60) is None          # sample only at 10 min


def test_first_age_reads_the_ten_minute_snapshot():
    """Owner 20 Oct: a 10-minute job that runs late (after the 15-minute snapshot overwrote last_m5) decides on the
    coin's 10-minute snapshot (m5_at10 / peak_at10); without one (skipped, dropped, old rows) it falls back to
    last_m5 / peak_m5 as before."""
    inside = next(f"s{i}" for i in range(1000) if in_sample(f"s{i}"))
    outside = next(f"s{i}" for i in range(1000) if not in_sample(f"s{i}"))
    # busy at 10, quiet by 15: still a busy download (was: skipped, or a weight-10 "sample")
    assert fetch_reason(coin(mint=outside, m5_at10=35, peak_at10=40, last_m5=3, peak_m5=40), 10) == "busy"
    assert fetch_reason(coin(mint=inside, m5_at10=35, peak_at10=40, last_m5=3, peak_m5=40), 10) == "busy"
    # quiet at 10, busy by 15: no download (was: downloaded as "busy")
    assert fetch_reason(coin(mint=outside, m5_at10=5, peak_at10=12, last_m5=50, peak_m5=50), 10) is None
    assert fetch_reason(coin(mint=inside, m5_at10=5, peak_at10=12, last_m5=50, peak_m5=50), 10) is None
    # busy earlier, quiet at 10, busy again at 15: the comparison sample, judged at 10 min
    assert fetch_reason(coin(mint=inside, m5_at10=4, peak_at10=60, last_m5=50, peak_m5=60), 10) == "sample"
    assert fetch_reason(coin(mint=outside, m5_at10=4, peak_at10=60, last_m5=50, peak_m5=60), 10) is None
    # a zero is a real 10-minute answer, not a missing one
    assert fetch_reason(coin(mint=outside, m5_at10=0, peak_at10=0, last_m5=50, peak_m5=50), 10) is None
    # no 10-minute snapshot: today's behaviour
    assert fetch_reason(coin(mint=outside, last_m5=50, peak_m5=50), 10) == "busy"
    assert fetch_reason(coin(mint=inside, last_m5=4, peak_m5=60), 10) == "sample"
    # the 60-minute top-up never reads the 10-minute snapshot
    assert fetch_reason(coin(mint="x", m5_at10=35, peak_at10=40, last_m5=3, trade_fetches=1), 60) is None
    assert fetch_reason(coin(mint="x", m5_at10=3, peak_at10=3, last_m5=40, trade_fetches=1), 60) == "busy"


def test_first_age_graduation_counts_only_by_the_due_time():
    """Owner 20 Oct: at 10 min "graduated" = graduated by the time the job was due (created + 10 min + 40 s), not by
    whenever a late job ran. The 60-minute top-up keeps its rule (graduated, still trading)."""
    t = 1792029000.0
    due = t + 600 + 40
    assert fetch_reason(coin(mint="x", created=t, migrated=due, m5_at10=3), 10) == "graduated"
    assert fetch_reason(coin(mint="x", created=t, migrated=due + 1, m5_at10=3), 10) is None
    assert fetch_reason(coin(mint="x", created=t, migrated=due + 1, last_m5=3), 10) is None      # no snapshot either
    assert fetch_reason(coin(mint="x", created=t, migrated=due + 1, m5_at10=40), 10) == "busy"
    assert fetch_reason(coin(mint="x", created=t, migrated=t + 3000, last_m5=3, trade_fetches=0), 60) == "graduated"


def test_trade_job_first_age_uses_the_ten_minute_snapshot():
    d, s = mk(clock=lambda: 1792030000.0)
    s.update_coin("m", m5_at10=35, peak_at10=35, last_m5=2, peak_m5=35)     # the 15-minute snapshot already landed
    s.schedule("m", "trades", 10, 1.0)
    h = PagedHttp([([tr(3), tr(2)], False)])
    trade_job(s, h, "m", 10)
    assert len(h.calls) == 1 and s.db.execute("SELECT state FROM checkpoints").fetchone()[0] == 2
    s.flush()
    row = json.loads(gzip.open(next((pathlib.Path(d.name) / "trades").glob("*.gz")), "rt").readline())
    assert row["why"] == "busy"
    s.close()
    d, s = mk()
    s.update_coin("m", m5_at10=4, peak_at10=12, last_m5=50, peak_m5=50)     # quiet at 10, busy at 15
    s.schedule("m", "trades", 10, 1.0)
    h = PagedHttp([])
    trade_job(s, h, "m", 10)
    assert h.calls == [] and s.db.execute("SELECT state FROM checkpoints").fetchone()[0] == 3
    s.close()


def test_sample_is_about_one_in_ten_and_stable():
    share = sum(in_sample(f"mint{i}") for i in range(5000)) / 5000
    assert 0.08 < share < 0.12
    assert in_sample("mint7") == in_sample("mint7")


def test_trade_job_tags_reason():
    d, s = mk(clock=lambda: 1792030000.0)
    s.update_coin("m", last_m5=50)
    s.schedule("m", "trades", 10, 1.0)
    trade_job(s, PagedHttp([([tr(3), tr(2)], False)]), "m", 10)
    s.flush()
    row = json.loads(gzip.open(next((pathlib.Path(d.name) / "trades").glob("*.gz")), "rt").readline())
    assert row["why"] == "busy" and row["age"] == 10
    s.close()


def test_first_download_may_go_deeper():
    """Owner 20 Oct: the 10-minute download may take TRADE_MAX_PAGES_FIRST pages (the busiest coins reach their
    launch); the 60-minute top-up keeps TRADE_MAX_PAGES. A grab that hits its own cap is saved (incomplete), not
    retried as a failed page."""
    from tracker.config import TRADE_MAX_PAGES, TRADE_MAX_PAGES_FIRST
    from tracker.trades import max_pages
    assert max_pages(10) == max_pages(10.0) == TRADE_MAX_PAGES_FIRST > TRADE_MAX_PAGES and max_pages(60) == TRADE_MAX_PAGES
    for age, cap in ((10, TRADE_MAX_PAGES_FIRST), (60, TRADE_MAX_PAGES)):
        d, s = mk(clock=lambda: 1792030000.0)
        s.update_coin("m", last_m5=500, m5_at10=500, peak_at10=500, trade_fetches=1 if age == 60 else 0,
                      last_slot=1 if age == 60 else None)
        s.schedule("m", "trades", age, 1.0)
        h = PagedHttp([([tr(10**6 - 2 * i), tr(10**6 - 2 * i - 1)], True) for i in range(cap + 5)])
        trade_job(s, h, "m", age)
        assert len(h.calls) == cap
        assert s.db.execute("SELECT state FROM checkpoints").fetchone()[0] == 2     # saved, not rescheduled
        s.flush()
        row = json.loads(gzip.open(next((pathlib.Path(d.name) / "trades").glob("*.gz")), "rt").readline())
        assert row["pages"] == cap and row["complete"] is False
        s.close()


def test_ten_minute_fallback_waits_for_a_full_first_grab():
    from tracker.config import PUMP_PER_MIN, TRADE_DEADLINE_S, TRADE_DELAY_S, TRADE_MAX_PAGES_FIRST
    from tracker.live_context import TEN_FALLBACK_S
    assert TEN_FALLBACK_S == 600 + TRADE_DELAY_S + TRADE_DEADLINE_S[10] + TRADE_MAX_PAGES_FIRST * 60 / PUMP_PER_MIN + 60


def test_first_download_failure_past_the_top_up_cap_is_retried():
    """A failed page between the top-up cap and the first-grab cap is a failure (retried, nothing saved), not a cap."""
    from tracker.config import TRADE_MAX_PAGES, TRADE_MAX_PAGES_FIRST, TRADE_RETRY_S

    class FailAt:
        def __init__(self, n): self.fail, self.calls = n, 0
        def get_json(self, url, params=None, timeout=20):
            self.calls += 1
            if self.calls == self.fail:
                return 429, None
            i = self.calls - 1
            return 200, {"trades": [tr(10**6 - 2 * i), tr(10**6 - 2 * i - 1)],
                         "pagination": {"nextCursor": f"c{i + 1}", "hasMore": True}}
    bad = (TRADE_MAX_PAGES + TRADE_MAX_PAGES_FIRST) // 2
    d, s = mk(clock=lambda: 5000.0)
    s.update_coin("m", last_m5=500, m5_at10=500, peak_at10=500)
    s.schedule("m", "trades", 10, 1.0, deadline=9000.0)
    h = FailAt(bad)
    trade_job(s, h, "m", 10)
    c = s.coin("m")
    assert h.calls == bad and c["last_slot"] is None and (c["trades_saved"] or 0) == 0
    assert tuple(s.db.execute("SELECT state, due FROM checkpoints").fetchone()) == (0, 5000.0 + TRADE_RETRY_S)
    s.close()


def test_an_on_time_first_grab_fits_the_live_ten_minute_window():
    """Owner 20 Oct review: a busy coin's live 10-minute row waits for its download; past 300 s it is 'late' for every
    idea. A full first grab that starts on time must land inside that window (3 s a page + a margin for answers)."""
    from tracker.config import PUMP_PER_MIN, TRADE_DELAY_S, TRADE_MAX_PAGES_FIRST
    from tracker.scanner import LIVE_MAX_LATE_S
    assert TRADE_DELAY_S + (TRADE_MAX_PAGES_FIRST - 1) * 60 / PUMP_PER_MIN + 20 <= LIVE_MAX_LATE_S[10]


if __name__ == "__main__": run(globals())
