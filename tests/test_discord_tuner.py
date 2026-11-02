"""The self-tuner (discord_bot/tuner.py): its settings file, the limits, every decision path, the tracker-log check, the
price outcome, reading day files as of a time, the kill switch, and the bot using the tuned values. Temp dirs only."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import gzip
import json
import random
import sqlite3
import tempfile
from tests._t import run
from discord_bot import tuner
from discord_bot.tuner import DAY, DEFAULTS, clamp, decide, grid, load

NOW = 1_800_000_000.0
D = dict(DEFAULTS, min_mc=25000.0)          # the scenarios below start from a $25K floor
F25 = [{"t": 0, "values": D}]              # a history saying the floor was $25K from the start


def tmp():
    return tempfile.TemporaryDirectory(ignore_cleanup_errors=True)


def test_settings_file_is_clamped_and_never_breaks():
    with tmp() as d:
        p = pathlib.Path(d) / "tuned.json"
        assert load(p) == DEFAULTS                                                    # no file
        p.write_text("{not json")
        assert load(p) == DEFAULTS
        p.write_text(json.dumps({"values": {"good": 5, "weak": 0.1, "min_mc": 1e9}}))
        assert load(p) == dict(DEFAULTS, min_mc=40000.0)                             # weak < good + 0.30 after clamping
        p.write_text(json.dumps({"values": {"good": 0.1, "weak": 9, "min_mc": 1}}))
        assert load(p) == {"good": 0.40, "weak": 2.50, "min_mc": 20000.0}
        p.write_text(json.dumps({"values": {"good": "nan", "weak": None, "min_mc": "x"}}))
        assert load(p) == DEFAULTS
        p.write_text(json.dumps({"values": {"good": 0.95, "weak": 1.1}}))    # 1.1 -> 1.20 < 0.95 + 0.30: both defaults
        assert load(p) == DEFAULTS
        p.write_text(json.dumps({"values": {"good": 0.9, "weak": 1.2, "min_mc": 30000}}))
        assert load(p) == {"good": 0.9, "weak": 1.2, "min_mc": 30000.0}
    assert DEFAULTS["good"] == 0.70 and DEFAULTS["weak"] == 1.60              # = score.RATING_*_VOL_MC
    from discord_bot.core import CALL_MIN_MC
    from discord_bot.score import RATING_GOOD_VOL_MC, RATING_WEAK_VOL_MC
    assert (RATING_GOOD_VOL_MC, RATING_WEAK_VOL_MC, CALL_MIN_MC) == (DEFAULTS["good"], DEFAULTS["weak"], DEFAULTS["min_mc"])


def test_grid_two_steps_inside_bounds():
    assert grid("min_mc", 25000) == [20000, 22500, 27500, 30000]
    assert grid("min_mc", 40000) == [35000, 37500]
    assert grid("good", 0.40) == [0.5, 0.6]
    assert grid("weak", 1.60) == [1.4, 1.5, 1.7, 1.8]
    assert grid("weak", 2.50) == [2.3, 2.4]


def call(t, mc, dump, x2=0, vm=None, kind="post"):
    return {"kind": kind, "t": t, "mint": f"m{t}", "mc": mc, "vm": vm, "dump": dump, "x2": x2}


def week(make, per_day=40, seed=1):
    """A window of calls: per_day a day over the 7 matured days, built by make(rng, t)."""
    rng = random.Random(seed)
    lo = NOW - DAY - 7 * DAY
    out = []
    for i in range(7 * per_day):
        t = lo + (i + 0.5) * 7 * DAY / (7 * per_day)
        out.append(make(rng, t))
    return out


def low_mc_dumps(rng, t):
    """Under $30K: 70% dump and few runners; over: 30% dump -- a higher floor keeps > 90% of the runners."""
    mc = rng.choice([26000, 28000, 32000, 36000, 45000, 60000, 80000, 120000])
    dump = int(rng.random() < (0.7 if mc < 30000 else 0.3))
    return call(t, mc, dump, x2=int(not dump and rng.random() < (0.1 if mc < 30000 else 0.5)))   # no vol/MC: bands
                                                                                                      # can't move


def test_floor_rises_when_both_halves_agree():
    calls = week(low_mc_dumps)
    values, rec = decide(calls, len(calls), [], NOW, None, values=D)
    assert rec["action"] == "switch" and rec["key"] == "min_mc" and values["min_mc"] == 30000.0, rec
    assert values["good"] == D["good"] and values["weak"] == D["weak"]       # one setting a day
    assert rec["old"] == 25000 and rec["new"] == 30000


def test_floor_kept_when_check_half_disagrees():
    split = NOW - DAY - 2 * DAY

    def make(rng, t):
        c = low_mc_dumps(rng, t)
        if t >= split and c["mc"] < 30000:
            c["dump"] = 0                                                      # the newest 2 days: low MC did fine
        return c
    calls = week(make)
    values, rec = decide(calls, len(calls), [], NOW, None, values=D)
    assert rec["action"] == "same" and values == D and rec.get("tried") == {"min_mc": 30000}, rec


def test_floor_never_cuts_more_than_a_third_or_runners():
    def make(rng, t):                                                          # most posts and runners sit under $30K
        mc = rng.choice([26000, 27000, 28000, 29000, 60000])
        dump = int(rng.random() < (0.6 if mc < 30000 else 0.2))
        return call(t, mc, dump, x2=int(mc < 30000 and not dump))
    calls = week(make)
    values, rec = decide(calls, len(calls), [], NOW, None, values=D)
    assert values["min_mc"] == 25000.0, rec


def test_bands_switch_only_with_a_wider_gap_and_big_bands():
    def make(rng, t):                                                          # dump risk climbs with vol/MC
        vm = rng.random() * 2.4
        return call(t, 60000, int(rng.random() < 0.02 + 0.38 * vm), vm=vm)
    calls = week(make, per_day=200)
    values, rec = decide(calls, len(calls), [], NOW, None, values=D)
    assert rec["action"] == "switch" and rec["key"] in ("good", "weak"), rec
    assert abs(values[rec["key"]] - D[rec["key"]]) <= 0.2 + 1e-9
    few = week(make, per_day=16)                                               # >= 100 fit posts but bands < 25 on check
    _, rec2 = decide(few, len(few), [], NOW, None, values=D)
    assert rec2["action"] != "switch" or rec2["key"] == "min_mc", rec2


def test_bands_need_three_points_of_widening():
    """Coordinator, 24 Oct: the Weak - Good gap must widen by BAND_MIN_WIDEN (3 points), not by any amount."""
    assert tuner.BAND_MIN_WIDEN == 0.03

    def posts(extra):                                  # moving Weak 1.60 -> 1.80 widens the gap by extra / 100
        out = [call(i, 60000, int(i < 10), vm=0.5) for i in range(30)]                    # Good: 1 in 3 dumps
        out += [call(100 + i, 60000, 0, vm=1.0) for i in range(30)]                       # OK
        out += [call(200 + i, 60000, int(i < 20), vm=1.7) for i in range(50)]             # Weak now, OK after
        out += [call(300 + i, 60000, int(i < 20 + extra), vm=2.0) for i in range(50)]     # Weak either way
        return out
    cand = dict(D, weak=1.8)
    ok2, gain2 = tuner.bands_pass(posts(2), D, cand)
    ok4, gain4 = tuner.bands_pass(posts(4), D, cand)
    assert abs(gain2 - 0.02) < 1e-9 and not ok2                                # 2 points: noise, no switch
    assert abs(gain4 - 0.04) < 1e-9 and ok4                                    # 4 points: a real widening


def test_idle_reasons():
    calls = week(low_mc_dumps)
    _, r = decide(calls, len(calls), [], NOW, "http 403 answers", values=D)
    assert r["action"] == "idle" and "pump.fun" in r["why"]
    _, r = decide(calls, int(len(calls) / 0.79), [], NOW, None, values=D)
    assert r["action"] == "idle" and "80%" in r["why"]
    thin = week(low_mc_dumps, per_day=12)                                      # 84 posts: fit < 100
    _, r = decide(thin, len(thin), [], NOW, None, values=D)
    assert r["action"] == "idle" and "too few" in r["why"]


def test_undo_after_two_bad_days_then_hold():
    t0 = NOW - 3 * DAY - 3600                                                  # switched 25K -> 30K 3 days ago
    hist = [{"t": t0, "action": "switch", "key": "min_mc", "old": 25000.0, "new": 30000.0,
             "values": dict(D, min_mc=30000.0)}]

    def make(rng, t):                                                          # since the switch: $25-30K calls did best
        mc = rng.choice([26000, 28000, 45000, 90000])
        bad = (0.1 if mc < 30000 else 0.6) if t >= t0 else 0.4
        return call(t, mc, int(rng.random() < bad), kind="shadow" if mc < 30000 and t >= t0 else "post")
    calls = week(make)
    values, rec = decide(calls, len(calls), hist, NOW, None)
    assert rec["action"] == "undo" and values["min_mc"] == 25000.0 and rec["hold_until"] == NOW + 7 * DAY, rec
    hist.append(rec)
    _, nxt = decide(calls, len(calls), hist, NOW + DAY, None)
    assert nxt["action"] == "idle" and "holding" in nxt["why"]
    _, later = decide(week(low_mc_dumps), 280, hist, NOW + 8 * DAY, None)
    assert later["action"] != "idle" or "holding" not in later["why"]


def test_undo_needs_good_data_and_enough_calls():
    """Review 24 Oct: no judging on a day the data can't be trusted, and never on a handful of calls."""
    t0 = NOW - 3 * DAY - 3600
    hist = [{"t": t0, "action": "switch", "key": "min_mc", "old": 25000.0, "new": 22500.0,
             "values": dict(D, min_mc=22500.0)}]
    calls = week(low_mc_dumps)
    _, rec = decide(calls, len(calls), hist, NOW, "http 500 answers")
    assert rec["action"] == "wait" and "not judged" in rec["why"], rec
    one = [call(t0 + 3600, 23000, 1)] + [call(t0 + 7200 + i, 60000, 0) for i in range(3)]
    _, rec = decide(one, len(one), hist, NOW, None)
    assert rec["action"] == "wait" and "too few" in rec["why"], rec


def test_junk_history_lines_are_skipped():
    with tmp() as d:
        p = pathlib.Path(d) / "h.jsonl"
        p.write_text('5\n[]\n{"values": {"min_mc": 30000}}\nnot json\n{"t": 1.0, "action": "idle", "values": {}}\n')
        assert tuner.read_history(p) == [{"t": 1.0, "action": "idle", "values": {}}]


def test_kept_and_wait():
    t0 = NOW - 3 * DAY - 3600
    hist = [{"t": t0, "action": "switch", "key": "min_mc", "old": 25000.0, "new": 30000.0,
             "values": dict(D, min_mc=30000.0)}]
    calls = week(low_mc_dumps)                                                 # the higher floor keeps doing better
    v, rec = decide(calls, len(calls), hist, NOW, None)
    assert rec["action"] == "kept" and v["min_mc"] == 30000.0, rec
    hist2 = [dict(hist[0], t=NOW - DAY)]                                       # only a day old: wait
    v2, rec2 = decide(calls, len(calls), hist2, NOW, None)
    assert rec2["action"] == "wait" and v2["min_mc"] == 30000.0
    assert tuner.pending(hist + [rec]) is None


def test_pump_trouble_from_the_tracker_log():
    epoch = lambda s: {"2026-10-24 10:00:00": NOW - 3600, "2026-10-22 10:00:00": NOW - 3 * DAY}[s]
    ok = "2026-10-24 10:00:00 http 429 swap-api.pump.fun: waiting 62s\n2026-10-22 10:00:00 http 403 swap-api.pump.fun (x)\n"
    assert tuner.pump_trouble(ok, NOW, epoch) is None                          # 429 is normal; the 403 is too old
    bad = "2026-10-24 10:00:00 http 403 swap-api.pump.fun (counted as s403; logged at most every 10 min)\n"
    assert "403" in tuner.pump_trouble(bad, NOW, epoch)
    net = "".join("2026-10-24 10:00:00 http error swap-api.pump.fun: ReadTimeout: x\n" for _ in range(10))
    assert "network" in tuner.pump_trouble(net, NOW, epoch)
    assert tuner.pump_trouble(net[: len(net) // 10 * 9], NOW, epoch) is None
    other = "2026-10-24 10:00:00 http 500 api.dexscreener.com (counted as s500)\n"
    assert tuner.pump_trouble(other, NOW, epoch) is None


def status_log(steps, odd_lines=True, lanes=True, restart_at=None):
    """A tracker.out over the last 24 h: one status line an hour with cumulative counters (+ the odd-answer lines the
    tracker logs at most every 10 min). steps: per hour, (calls, {code: failures}). restart_at: the hour the tracker
    restarted (its counters start again from zero)."""
    clock = {f"2026-10-24 {h:02d}:00:00": NOW - (24 - h) * 3600 + 60 for h in range(24)}
    lines, calls, fails = [], 0, {}
    for h, (n, f) in enumerate(steps):
        if h == restart_at:
            calls, fails = 0, {}
        calls += n
        for k, v in f.items():
            fails[k] = fails.get(k, 0) + v
        c = {"calls": calls, "s429": 3 * h, "errors": 0, "bad_json": 0, **{f"s{k}": v for k, v in fails.items()}}
        counts = f"pump_lanes={{'candles': {c}, 'trades': {{'calls': 9}}}}" if lanes else f"pump={c}"
        ts = f"2026-10-24 {h:02d}:00:00"
        lines.append(f"{ts} status feed={{'created': 1}} {counts} done={{}}")
        if odd_lines and f:
            lines.append(f"{ts} http {sorted(f)[0]} frontend-api-v3.pump.fun (counted; logged at most every 10 min)")
    return "\n".join(lines) + "\n", lambda s: clock[s]


def test_pump_trouble_counts_the_share_of_failed_candle_calls():
    log, ep = status_log([(500, {"410": 500})] * 24, lanes=False)            # 28 Oct: every call 410
    assert "410" in tuner.pump_trouble(log, NOW, ep)
    log, ep = status_log([(100, {"404": 5, "503": 3})] * 24)                  # the usual ~8% 404 / 503: runs
    assert tuner.pump_trouble(log, NOW, ep) is None
    log, ep = status_log([(100, {"400": 30, "404": 5})] * 24)                 # 1 Nov: ~30% 400s: idles
    assert "candle calls failed" in tuner.pump_trouble(log, NOW, ep) and "400" in tuner.pump_trouble(log, NOW, ep)
    log, ep = status_log([(100, {})] * 24)                                    # no failures: runs
    assert tuner.pump_trouble(log, NOW, ep) is None


def test_pump_trouble_survives_a_tracker_restart_and_falls_back_with_few_calls():
    steps = [(100, {"404": 2})] * 12 + [(100, {"410": 90})] * 12
    log, ep = status_log(steps, restart_at=12)          # counters start over at hour 12; hour 0 is the baseline
    assert "1102 of 2300 candle calls failed (http 404, 410)" == tuner.pump_trouble(log, NOW, ep)
    log, ep = status_log([(100, {"404": 5})] * 12 + [(100, {"404": 5})] * 12, restart_at=12)
    assert tuner.pump_trouble(log, NOW, ep) is None                           # a restart alone isn't trouble
    log, ep = status_log([(1, {"404": 1})] * 24)                              # 24 calls: too few to count -> as before
    assert "404" in tuner.pump_trouble(log, NOW, ep)


def test_outcome():
    t = 1000.0
    c5 = (t + 26 * 3600, [(t - 300, 1, 1, 1, 1.0)] + [(t + i * 300, 1, 1.1, 0.9, 1.0) for i in range(300)])
    assert tuner.outcome(None, c5, t) == {"dump": 0, "x2": 0}
    dumped = (c5[0], c5[1][:3] + [(t + 600, 1, 1, 0.4, 0.4)] + [(t + i * 300, 1, 2.5, 0.4, 0.4) for i in range(3, 300)])
    assert tuner.outcome(None, dumped, t) == {"dump": 1, "x2": 1}             # -50% first, then 2.5x the call price
    short = (t + 5 * 3600, c5[1][:60])
    assert tuner.outcome(None, short, t) is None                               # candles cover < 23 h
    assert tuner.outcome(None, None, t) is None


def write_day(folder, kind, day, rows):
    p = pathlib.Path(folder) / kind
    p.mkdir(parents=True, exist_ok=True)
    with gzip.open(p / f"{day}.jsonl.gz", "wt", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def pair(mc, vol, h1=50, m5=5, dex="pumpswap", tx_m5=40):
    return {"dex": dex, "mc": mc, "fdv": mc, "vol": {"h1": vol}, "chg": {"h1": h1, "m5": m5},
            "tx": {"m5": {"buys": tx_m5 // 2, "sells": tx_m5 - tx_m5 // 2}, "h1": {"buys": 10, "sells": 10}}}


def test_gather_reads_as_of_now_and_finds_shadows():
    with tmp() as d:
        now = 1_792_800_000.0                                                  # 23 Oct 2026
        day = lambda t: __import__("datetime").datetime.fromtimestamp(t, __import__("datetime").timezone.utc).strftime(
            "%Y-%m-%d")
        tp = now - 2 * DAY                                                     # a post, 2 days ago
        ts = now - 3 * DAY                                                     # a shadow, 3 days ago
        db = sqlite3.connect(pathlib.Path(d) / "state.db")
        db.execute("CREATE TABLE tracked(message_id TEXT, mint TEXT, channel TEXT, posted REAL, ref_px REAL, ref_mc REAL,"
                   " score INTEGER, band TEXT, hit TEXT, best REAL, last REAL, final REAL, done INTEGER, checked REAL,"
                   " late INTEGER, shown REAL)")
        db.execute("CREATE TABLE kv(key TEXT PRIMARY KEY, value TEXT)")
        db.execute("CREATE TABLE posted(mint TEXT PRIMARY KEY, ts REAL)")
        db.execute("INSERT INTO tracked(message_id, mint, channel, posted, ref_mc) VALUES('1', 'POSTpump', '10', ?, 50000)",
                   (tp,))
        db.execute("INSERT INTO posted VALUES('NOREpump', ?)", (ts - 60,))   # posted without tracking: not a shadow
        db.execute("INSERT INTO kv VALUES('bundle_skip:SKIPpump', ?)", (str(now + 3600),))   # skipped only later
        db.execute("INSERT INTO tracked(message_id, mint, channel, posted, ref_mc) VALUES('2', 'TESTpump', '50', ?, 50000)",
                   (tp,))
        db.commit()
        db.close()
        snaps = [{"mint": "POSTpump", "age": 30, "ts": tp - 600, "pairs": [pair(48000, 24000)]},
                 {"mint": "SHADpump", "age": 15, "ts": ts, "pairs": [pair(22000, 9000)]},
                 {"mint": "SHADpump", "age": 30, "ts": ts + 900, "pairs": [pair(23000, 9000)]},
                 {"mint": "HIGHpump", "age": 15, "ts": ts, "pairs": [pair(26000, 9000)]},       # over the floor: not shadow
                 {"mint": "NOREpump", "age": 15, "ts": ts, "pairs": [pair(22000, 9000)]},
                 {"mint": "SKIPpump", "age": 15, "ts": ts, "pairs": [pair(21000, 9000)]},
                 {"mint": "FALLpump", "age": 15, "ts": ts, "pairs": [pair(22000, 9000, m5=-20)]},  # falling: no
                 {"mint": "THINpump", "age": 15, "ts": ts, "pairs": [pair(22000, 1000, dex="pumpfun")]},  # unbacked
                 {"mint": "QUIEpump", "age": 15, "ts": ts, "pairs": [pair(22000, 9000, tx_m5=10)]},  # not busy
                 {"mint": "OLDDpump", "age": 1440, "ts": ts, "pairs": [pair(22000, 9000)]},  # a day old: off the list
                 {"mint": "LATEpump", "age": 15, "ts": now + 60, "pairs": [pair(22000, 9000)]}]    # after now
        for t in (tp, ts):
            write_day(d, "snapshots", day(t), [s for s in snaps if day(s["ts"]) == day(t)])
        write_day(d, "snapshots", day(now + 60), [snaps[-1]])

        def candles(t0, peak):
            return [(t0 - 300, 1, 1, 1, 1.0)] + [(t0 + i * 300, 1, peak, 0.8, 1.0) for i in range(300)]
        write_day(d, "candles", day(now), [
            {"mint": "POSTpump", "interval": "5m", "fetched": tp + 26 * 3600, "candles": candles(tp, 2.2)},
            {"mint": "SHADpump", "interval": "5m", "fetched": ts + 26 * 3600, "candles": candles(ts, 1.2)},
            {"mint": "SHADpump", "interval": "5m", "fetched": now + 600, "candles": candles(ts, 9.0)},   # later: unseen
            {"mint": "SKIPpump", "interval": "5m", "fetched": ts + 26 * 3600, "candles": candles(ts, 1.2)}])
        calls, n, st = tuner.gather(now, [d], pathlib.Path(d) / "state.db", F25, channel="10")
        by = {c["mint"]: c for c in calls}
        assert n == 1 and set(by) == {"POSTpump", "SHADpump", "SKIPpump"}, by   # skipped after `now`: a shadow then
        assert by["POSTpump"]["kind"] == "post" and abs(by["POSTpump"]["vm"] - 0.5) < 1e-9 and by["POSTpump"]["x2"] == 1
        assert by["SHADpump"]["kind"] == "shadow" and by["SHADpump"]["t"] == ts and by["SHADpump"]["mc"] == 22000
        assert by["SHADpump"]["x2"] == 0                                       # the fetch after `now` is not used
        calls2, _, _ = tuner.gather(now, [d], pathlib.Path(d) / "state.db",
                                    [{"t": ts - DAY, "values": dict(D, min_mc=20000.0)}], channel="10")
        assert "SHADpump" not in {c["mint"] for c in calls2}                   # floor $20K then: it wasn't under it
        db = sqlite3.connect(pathlib.Path(d) / "state.db")                     # gather opened it read-only: unchanged
        assert db.execute("SELECT COUNT(*) FROM tracked").fetchone()[0] == 2
        db.execute("INSERT INTO kv VALUES('volmc:1', '1.9')")                 # the bot's own number wins over the snapshot
        db.commit()
        db.close()
        calls3, _, st3 = tuner.gather(now, [d], pathlib.Path(d) / "state.db", F25, channel="10")
        assert {c["mint"]: c["vm"] for c in calls3}["POSTpump"] == 1.9 and st3["posts_with_bot_vm"] == 1
        assert tuner.gather(now, [d], pathlib.Path(d) / "state.db", F25, channel=None)[1] == 0   # never guess a channel
        snap = pathlib.Path(d) / "snapshots" / f"{day(ts)}.jsonl.gz"           # a member cut off by a killed flush
        good = snap.read_bytes()
        snap.write_bytes(good[:len(good) // 2] + good)
        tuner.gather(now, [d], pathlib.Path(d) / "state.db", F25, channel="10")   # doesn't raise


def test_run_off_switch_and_files():
    with tmp() as d:
        old = (tuner.DATA, tuner.TUNED, tuner.HISTORY, tuner.NOTE, tuner.OFF, tuner.TRACKER_DATA)
        p = pathlib.Path(d)
        tuner.DATA, tuner.TUNED, tuner.HISTORY, tuner.NOTE, tuner.OFF = p, p / "tuned.json", p / "h.jsonl", \
            p / "note.txt", p / "TUNER_OFF"
        tuner.TRACKER_DATA = p / "v1"
        try:
            tuner.OFF.write_text("")
            rec = tuner.run(now=NOW, send=False)
            assert rec["action"] == "off" and not tuner.TUNED.exists()
            assert json.loads(tuner.HISTORY.read_text().splitlines()[-1])["action"] == "off"
            assert "off" in tuner.NOTE.read_text()
            tuner.OFF.unlink()
            rec = tuner.run(now=NOW, send=False)                               # no state.db: an error record + note
            assert rec["action"] == "error" and "nothing changed" in tuner.NOTE.read_text() and rec["values"] == DEFAULTS
            sqlite3.connect(p / "state.db").executescript(
                "CREATE TABLE tracked(message_id TEXT, mint TEXT, channel TEXT, posted REAL, ref_mc REAL);"
                "CREATE TABLE kv(key TEXT PRIMARY KEY, value TEXT);")
            rec = tuner.run(now=NOW, send=False)                               # no data at all: idle, values unchanged
            assert rec["action"] == "idle" and not tuner.TUNED.exists() and rec["values"] == DEFAULTS, rec
            before = tuner.HISTORY.read_text()
            tuner.run(now=NOW, dry=True)                                       # dry: nothing written
            assert tuner.HISTORY.read_text() == before
        finally:
            tuner.DATA, tuner.TUNED, tuner.HISTORY, tuner.NOTE, tuner.OFF, tuner.TRACKER_DATA = old


def test_bot_uses_tuned_floor_and_cuts():
    from tests.test_discord_events import FreshDex, coin, make_runner
    with tmp() as d:
        f = pathlib.Path(d) / "tuned.json"
        dr, r = make_runner([coin(1)])                                         # coin(1): $30K on the Running list
        r.tuned_path = f
        f.write_text(json.dumps({"values": {"min_mc": 32500}}))
        assert r.tick(1_800_000_000.0) == [] and len(r.queue) == 0             # under the tuned floor: not offered
        f.write_text(json.dumps({"values": {"min_mc": 20000, "good": 1.0, "weak": 1.4}}))
        out = r.tick(1_800_000_000.0)
        post = [o for o in out if o[0] == "post"]
        assert post and post[0][4]["band"] == "good"                           # vol/MC 50K/99K = 0.51 (Good either way)
        r2_dir, r2 = make_runner([coin(2)], dex=FreshDex(mc=40000.0))
        r2.tuned_path = f
        f.write_text(json.dumps({"values": {"good": 1.0, "weak": 1.4}}))     # vol/MC 50K/40K = 1.25: Good under 1.0? no
        out2 = [o for o in r2.tick(1_800_000_000.0) if o[0] == "post"]
        assert out2 and out2[0][4]["band"] == "ok"                             # 1.25 is between 1.0 and 1.4
        f.write_text("broken")
        r3_dir, r3 = make_runner([coin(3)], dex=FreshDex(mc=40000.0))
        r3.tuned_path = f
        out3 = [o for o in r3.tick(1_800_000_000.0) if o[0] == "post"]
        assert out3 and out3[0][4]["band"] == "ok" and r3.tuned == DEFAULTS           # 1.25 with defaults 0.70/1.60: OK
        r3.accepted(out3[0][3], 1_800_000_000.0, channel="10", message_id="m9", meta=out3[0][4])
        assert float(r3.state.get("volmc:m9")) == 1.25                         # what the tuner will judge this post on
        dr.cleanup(), r2_dir.cleanup(), r3_dir.cleanup()


def test_known_up_to_reads_where_the_list_ends():
    """A late fetch since the 29 Oct switch stops at the tracker's cut: a call isn't 'covered' past it."""
    assert tuner.known_up_to({"fetched": 500.0}) == 500.0                        # old records: their fetch time
    assert tuner.known_up_to({"fetched": 500.0, "until": 300.0}) == 300.0
    assert tuner.known_up_to({"fetched": 200.0, "until": 300.0}) == 200.0
    assert tuner.known_up_to({"fetched": 500.0, "until": "x"}) == 500.0


if __name__ == "__main__": run(globals())
