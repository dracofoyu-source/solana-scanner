import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import gzip
import json
import tempfile
from tests._t import run
from tracker.store import Store
from tracker.trades import (fetch_new_trades, fetch_reason, gate, in_sample, launch_missing, parse_trade, program_code,
                            save_trades, slot_key, trade_job, v3_slot_key)

BLOCK0 = 462_000_000                       # a 29 Oct-like slot: tr(n) is in block BLOCK0 + n


def key(n, tx=0):
    return (BLOCK0 + n) * 10**6 + tx


def tr(slot, wallet="W", side="buy", ts=1792030000, tx=0, event=3, venue="pump", **kw):
    """A pump.fun website-API trade (the shape seen 29 Oct) in block BLOCK0 + slot."""
    block = BLOCK0 + slot
    t = {"ordinalKey": f"{block}-{tx}-{event}-{(ts + slot) * 1000}", "blockId": str(block), "txIndex": tx,
         "eventIndex": event, "blockTimeMs": (ts + slot) * 1000, "txId": f"sig{slot}-{tx}-{event}", "legIndex": 0,
         "late": False, "isBackfill": False, "side": side, "kind": "swap", "venue": venue,
         "pool": {"chainId": "solana:x", "address": "P"}, "trader": {"address": wallet},
         "baseAmount": {"raw": "1000000000", "decimals": 6}, "quoteAmount": {"raw": "500000000", "decimals": 9},
         "quote": {"id": "11111111111111111111111111111111", "decimals": 9}, "priceQuote": "0.0000000280",
         "valueNative": "0.5"}
    t.update(kw)
    return t


def body(trades, cursor=None):
    return {"trades": trades, "cursor": cursor, "source": "indexed", "aggregates": {}}


class PagedHttp:
    """pages: list of (trades newest-first, more)."""
    def __init__(self, pages): self.pages, self.calls = pages, []
    def get_json(self, url, params=None, timeout=20):
        self.calls.append(params)
        i = len(self.calls) - 1
        trades, more = self.pages[i]
        return 200, body(trades, f"cur{i + 1}" if more else None)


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
    trades, complete, pages = fetch_new_trades(h, "m", key(3))
    assert [t.row[6] for t in trades] == [key(s) for s in range(4, 11)]
    assert complete is True and pages == 2
    assert h.calls == [{"limit": 100}, {"limit": 100, "cursor": "cur1"}]    # no old cursor "0" / minSolAmount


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
    return 200, body([tr(s) for s in slots], cursor if more else None)


def test_odd_pages_never_count_as_complete():   # practice-trader review 16 Oct: a hole must not look complete
    first = page(range(10, 5, -1), True)
    odd = {"empty page that says there is more": (200, body([], "c2")),
           "error body": (200, {"error": "internal"}),
           "no cursor key": (200, {"trades": [tr(5)], "source": "indexed"}),
           "empty cursor": (200, body([tr(5)], "")),
           "not pump.fun's own index": (200, {**body([tr(5)]), "source": "vendor"}),
           "no source": (200, {"trades": [tr(5)], "cursor": None}),
           "trades not a list": (200, {**body([]), "trades": "x"}),
           "410 deprecated": (410, None),
           "503 degraded lanes": (503, None)}
    for name, bad in odd.items():
        trades, complete, pages = fetch_new_trades(RawHttp([first, bad]), "m", None)
        assert complete is False and pages == 2, name
    trades, complete, _ = fetch_new_trades(RawHttp([(200, {"error": "x"})]), "m", None)
    assert complete is False and trades == []


def test_trade_it_cannot_read_is_a_bad_page():   # a key of 0 would stop the grab early, as if caught up
    no_block = dict(tr(4)); no_block.pop("blockId")
    no_time = tr(4, blockTimeMs=0)
    odd_side = tr(4, side="swap")
    big_tx = tr(4, tx=10**6)                       # would no longer fit block x 1e6 + tx
    no_amount = dict(tr(4)); no_amount.pop("baseAmount")
    no_trader = dict(tr(4)); no_trader.pop("trader")
    for bad in (no_block, no_time, odd_side, big_tx, no_amount, no_trader):
        ans = (200, body([tr(9), bad]))
        trades, complete, pages = fetch_new_trades(RawHttp([ans]), "m", key(2))
        assert complete is False and pages == 1


def test_quiet_coin_page_is_complete():         # nothing new since the last grab: the answer starts at the known trade
    trades, complete, pages = fetch_new_trades(RawHttp([page([7, 6], False)]), "m", key(7))
    assert trades == [] and complete is True and pages == 1


def test_cut_short_answers_never_complete():    # pump.fun lists the whole history: these shapes mean a cut-short reply
    empty = (200, body([]))
    assert fetch_new_trades(RawHttp([empty]), "m", key(7))[1] is False     # a top-up that never reached slot 7
    assert fetch_new_trades(RawHttp([empty]), "m", None)[1] is False       # an empty first grab of a busy coin
    assert fetch_new_trades(RawHttp([page([12, 11], False)]), "m", key(7))[1] is False


def test_known_trade_found_before_other_checks():
    no_block = dict(tr(3)); no_block.pop("blockId")
    ans = (200, body([tr(12), tr(9), no_block], "c1"))
    trades, complete, pages = fetch_new_trades(RawHttp([ans]), "m", key(9))
    assert complete is True and [t.row[6] for t in trades] == [key(12)]


def test_save_trades_updates_coin():
    d, s = mk(clock=lambda: 1792030000.0)
    rows = [parse_trade(t, "m") for t in (tr(7, "A"), tr(8, "B", "sell"), tr(9, "A"))]
    assert save_trades(s, "m", 2, rows, True, 1, 1792030000.0) == 3
    c = s.coin("m")
    assert (c["last_slot"], c["trades_saved"], c["trade_fetches"]) == (key(9), 3, 1)
    s.flush()
    f = next((pathlib.Path(d.name) / "trades").glob("*.jsonl.gz"))
    row = json.loads(gzip.open(f, "rt", encoding="utf-8").readline())
    w = [t[1] for t in row["new"]]
    assert w[0] == w[2] != w[1]
    assert row["new"][1][2] == "s" and row["new"][0][6] == "c" and row["new"][0][7] == key(7)
    assert row["src"] == "fe-v3" and list(row)[:7] == ["mint", "age", "fetched", "pages", "complete", "why", "new"]
    s.close()


def test_real_website_trade_gives_the_old_row():
    """A real 29 Oct website-API trade (3GbTr1f5..., its creation buy) -> the row the old list gave, field by field."""
    t = {"ordinalKey": "462129369-207-3-1793116612000", "blockId": "462129369", "txIndex": 207, "eventIndex": 3,
         "blockTimeMs": 1793116612000, "txId": "3ydc", "legIndex": 0, "late": False, "isBackfill": False,
         "side": "buy", "kind": "swap", "venue": "pump", "pool": {"chainId": "solana:x", "address": "5koc"},
         "trader": {"address": "D1Xz8GMudaNfJoaXfLSJsNJNkNVp4XEQCx5iQG7xYrHm"},
         "baseAmount": {"raw": "17376518166910", "decimals": 6}, "quoteAmount": {"raw": "493827159", "decimals": 9},
         "quote": {"id": "11111111111111111111111111111111", "decimals": 9}, "priceUsd": "0.0000029",
         "priceQuote": "0.000000028887029972", "quotePriceUsd": "100.8", "valueUsd": "49.8", "valueNative": "0.493827159"}
    p = parse_trade(t, "3GbT")
    assert p.wallet == "D1Xz8GMudaNfJoaXfLSJsNJNkNVp4XEQCx5iQG7xYrHm"
    assert p.row == [1793116612, "b", float("0.493827159"), float("17376518.16691"), float("0.000000028887029972"),
                     "c", 462129369000207]
    assert p.order == (462129369, 207, 3, 0)


def test_website_key_equals_the_old_slot_index_prefix():
    """The website API's cursor holds the old 26-digit id (block 12 + tx 6 + event 8): same first 18 digits."""
    old = "00046215376400038700000003"
    assert v3_slot_key({"blockId": "462153764", "txIndex": 387}) == slot_key(old) == 462153764000387
    assert v3_slot_key({"blockId": "462153764", "txIndex": 0}) == slot_key("0004621537640000000000")


def test_pumpswap_wrapped_sol_and_per_coin_wallet():
    """PumpSwap trades quote wrapped SOL; the bot the old list showed as a per-coin token account gets one wallet per
    coin, as the lab learned it."""
    bot = "HTVZVEQMBsNanubDPTs3CxDAEGNFQHJY8c1441iy2S5r"
    t = tr(5, wallet=bot, side="sell", venue="pump_amm",
           quote={"id": "So11111111111111111111111111111111111111112", "decimals": 9},
           quoteAmount={"raw": "9833509", "decimals": 9}, priceQuote="0.000000019501894272")
    a, b = parse_trade(t, "mintA"), parse_trade(t, "mintB")
    assert a.wallet == f"{bot}:mintA" != b.wallet == f"{bot}:mintB"
    assert a.row[1:3] == ["s", 0.009833509] and a.row[5] == "a"
    assert parse_trade(tr(5, wallet="Other"), "mintA").wallet == "Other"


def test_odd_quotes_and_kinds():
    usdc = tr(5, quote={"id": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "decimals": 6},
              quoteAmount={"raw": "50000000", "decimals": 6}, valueNative="0.4", priceQuote="0.05")
    p = parse_trade(usdc, "m")                     # a curve priced in USDC: its SOL value, and SOL per token from it
    assert p.row[2] == 0.4 and abs(p.row[4] - 0.4 / 1000.0) < 1e-15
    no_dec = tr(5, quoteAmount={"raw": "500000000"}, quote={"id": "11111111111111111111111111111111"})
    assert parse_trade(no_dec, "m").row[2] == 0.5  # SOL without its decimals (seen on a Raydium-launched coin): 9
    assert parse_trade(tr(5, kind="add_liquidity"), "m") is None
    # a page of only a non-swap event still reads as a page; it saves nothing
    trades, complete, _ = fetch_new_trades(RawHttp([(200, body([tr(5, kind="migrate")]))]), "m", None)
    assert trades == [] and complete is False      # an empty first grab is still cut short


def test_saved_in_tape_order_whatever_the_page_order():
    """Events of one transaction share a key; they are saved by event (then leg), and a trade seen on two pages (the
    list grew between calls) counts once."""
    p1 = [tr(9, event=5, wallet="C"), tr(9, event=1, wallet="A"), tr(9, event=3, wallet="B"), tr(8)]
    p2 = [tr(8), tr(7)]
    trades, complete, pages = fetch_new_trades(PagedHttp([(p1, True), (p2, False)]), "m", None)
    assert [t.order[2] for t in trades if t.row[6] == key(9)] == [1, 3, 5]
    assert [t.wallet for t in trades][-3:] == ["A", "B", "C"]
    assert len(trades) == 5 and complete is True and pages == 2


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
                return 200, body([tr(s) for s in range(10, 5, -1)], "c1")
            return 0, None
    d, s = mk(clock=lambda: 5000.0)
    s.update_coin("m", last_m5=50, last_slot=key(2))
    s.schedule("m", "trades", 10, 1.0, deadline=6000.0)
    trade_job(s, HalfBad(), "m", 10)
    c = s.coin("m")
    assert c["last_slot"] == key(2) and c["trades_saved"] == 0  # nothing lost: the retry starts from slot 2
    assert tuple(s.db.execute("SELECT state, due FROM checkpoints").fetchone()) == (0, 5060.0)   # retried in 60 s
    s.close()



def test_slot_key_handles_both_id_formats():
    assert slot_key("0004572166510008620000") == 457216651000862            # 22 digits
    assert slot_key("00045695242800069100030304") == 456952428000691        # 26 digits: too big for SQLite as a whole
    assert slot_key("00045695242800069100030304") < slot_key("0004572166510008620000")


def test_save_trades_keeps_old_and_new_keys_comparable():
    """A coin with an old-list grab (last_slot from a slotIndexId) topped up from the website API: one key scale."""
    d, s = mk()
    s.update_coin("m", last_slot=slot_key("00046200000500000300000001"))     # block 462000005, tx 3
    t = parse_trade(tr(5, tx=4), "m")                                        # same block, a later transaction
    assert t.row[6] > s.coin("m")["last_slot"]
    assert save_trades(s, "m", 60, [t], True, 1, 1792030000.0) == 1        # no OverflowError
    assert s.coin("m")["last_slot"] == key(5, tx=4)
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
            return 200, body([tr(10**6 - 2 * i), tr(10**6 - 2 * i - 1)], f"c{i + 1}")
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


def test_pumpswap_trade_without_a_price_keeps_the_page():
    """29 Oct review: some PumpSwap pools give priceQuote null on every trade (7 of 15 graduated coins). The fill price
    stands in (counted per record), never a failed page that drops the whole grab."""
    wsol = {"id": "So11111111111111111111111111111111111111112", "decimals": 9}
    none = tr(5, venue="pump_amm", quote=wsol, priceQuote=None, priceUsd=None)
    empty = tr(4, venue="pump_amm", quote=wsol, priceQuote="")
    p = parse_trade(none, "m")
    assert p.filled is True and p.row[4] == 0.5 / 1000.0 and parse_trade(tr(5), "m").filled is False
    trades, complete, pages = fetch_new_trades(RawHttp([(200, body([none, empty, tr(3)]))]), "m", None)
    assert complete is True and len(trades) == 3
    d, s = mk()
    save_trades(s, "m", 10, trades, True, 1, 1792030000.0)
    s.flush()
    row = json.loads(gzip.open(next((pathlib.Path(d.name) / "trades").glob("*.gz")), "rt").readline())
    assert row["price_fill"] == 2 and "launch_missing" not in row
    s.close()


def test_launch_missing_finds_the_creators_launch_buy():
    creator_buy = parse_trade({**tr(1), "baseAmount": {"raw": "35209187471000", "decimals": 6}}, "m")
    others = [parse_trade(tr(i), "m") for i in (2, 3)]
    assert launch_missing(others + [creator_buy], 35209187.471) is False
    assert launch_missing(others, 35209187.471) is True                 # the creation block isn't in the list
    sold = parse_trade({**tr(4, side="sell"), "baseAmount": {"raw": "35209187471000", "decimals": 6}}, "m")
    assert launch_missing(others + [sold], 35209187.471) is True        # a sell of the same amount is no launch buy
    assert launch_missing(others, None) is False and launch_missing(others, 0.0) is False   # no launch buy to find


def test_first_grab_without_the_launch_block_is_not_complete():
    """pump.fun's website list lacks some coins' creation block (6 of 40): such a first grab is saved, but NOT complete,
    so the lab gives the coin no trade clues (dataset.coverage reads the first grab's flag). Later grabs aren't checked."""
    buy = {"baseAmount": {"raw": "35209187471000", "decimals": 6}}
    for with_buy, want in ((True, True), (False, False)):
        d, s = mk(clock=lambda: 1792030000.0)
        s.update_coin("m", last_m5=50, initial_buy=35209187.471)
        s.schedule("m", "trades", 10, 1.0)
        page_ = [tr(3), tr(2)] + ([{**tr(1), **buy}] if with_buy else [])
        trade_job(s, PagedHttp([(page_, False)]), "m", 10)
        s.flush()
        row = json.loads(gzip.open(next((pathlib.Path(d.name) / "trades").glob("*.gz")), "rt").readline())
        assert row["complete"] is want and row.get("launch_missing", False) is (not want)
        assert s.coin("m")["trades_saved"] == len(page_)                  # the trades are kept either way
        s.close()
    d, s = mk(clock=lambda: 1792030000.0)                                 # a top-up: its start is the last saved trade
    s.update_coin("m", last_m5=50, initial_buy=35209187.471, last_slot=key(1), trade_fetches=1)
    s.schedule("m", "trades", 60, 1.0)
    trade_job(s, PagedHttp([([tr(3), tr(2), tr(1)], False)]), "m", 60)
    s.flush()
    row = json.loads(gzip.open(next((pathlib.Path(d.name) / "trades").glob("*.gz")), "rt").readline())
    assert row["complete"] is True and "launch_missing" not in row
    s.close()


if __name__ == "__main__": run(globals())
