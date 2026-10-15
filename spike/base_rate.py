"""Base-rate check (SPIKE): how often does an ordinary new coin 10x after a given age?

For a random sample of recorded coins that are at least MIN_AGE_H old, download pump.fun 1-minute candles (in SOL,
so SOL's own price moves don't count) and, for each decision moment T (coin age in minutes), take the "buyable"
price = close of the candle one minute after T (an alert at T, bought ~a minute later), then the highest high after
that within the coin's history so far (<= 24 h). Prints the share of coins that reached 2x/3x/5x/10x.

Usage: python spike/base_rate.py [sample_size | candidates] [min_age_hours]
"""
import gzip
import json
import os
import random
import statistics
import sys
import time

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CANDLES = "https://swap-api.pump.fun/v2/coins/{mint}/candles"
MOMENTS = [2, 5, 10, 15, 30, 60]
MULTS = [2, 3, 5, 10]


def load_events():
    creates, migrated = {}, set()
    folder = os.path.join(ROOT, "data", "events")
    for name in sorted(os.listdir(folder)):
        with gzip.open(os.path.join(folder, name), "rt", encoding="utf-8") as f:
            for line in f:
                d = json.loads(line)
                if d.get("ev") == "create":
                    creates[d["mint"]] = d
                elif d.get("ev") == "migrate":
                    migrated.add(d.get("mint"))
    return creates, migrated


def candles(session, mint, created_ts):
    r = session.get(CANDLES.format(mint=mint), timeout=20,
                    params={"interval": "1m", "limit": 1000, "currency": "SOL",
                            "createdTs": int((created_ts - 120) * 1000)})
    if r.status_code == 429:                         # pump.fun's edge: obey Retry-After
        time.sleep(int(r.headers.get("Retry-After") or 60) + 2)
        return candles(session, mint, created_ts)
    r.raise_for_status()
    rows = [(c["timestamp"] / 1000, float(c["close"]), float(c["high"])) for c in r.json()]
    return sorted(rows)


def outcome(rows, created, t_min, horizon_s=24 * 3600):
    """Return (entry_price, max_high_after, seconds_to_10x or None) or None if the coin never traded by T."""
    t_alert = created + t_min * 60
    t_buy = t_alert + 60
    if t_buy > time.time():
        return None                                  # that moment hasn't happened yet
    before =[r for r in rows if r[0] <= t_buy]
    if not before or not [r for r in rows if r[0] <= t_alert]:
        return None                                  # no trade by the decision moment -> not alertable
    entry = before[-1][1]
    after = [r for r in rows if t_buy < r[0] <= created + horizon_s]
    hi = max((r[2] for r in after), default=entry)
    t10 = next((r[0] - t_alert for r in after if r[2] >= 10 * entry), None)
    return entry, hi, t10


def candidate_mints(creates, migrated):
    """Coins that could possibly have run: graduated, busy at 60 min (trades captured), or seen >= 2x at any later
    DexScreener snapshot vs. any earlier one. Everything else is assumed not to have run (run 1: 0 of 215 random)."""
    cands = set(migrated)
    tfolder = os.path.join(ROOT, "data", "trades")
    for name in os.listdir(tfolder):
        for line in gzip.open(os.path.join(tfolder, name), "rt", encoding="utf-8"):
            cands.add(json.loads(line)["mint"])
    mcs = {}
    dfolder = os.path.join(ROOT, "data", "dex")
    for name in sorted(os.listdir(dfolder)):
        for line in gzip.open(os.path.join(dfolder, name), "rt", encoding="utf-8"):
            d = json.loads(line)
            mc = max((p.get("mc") or p.get("fdv") or 0 for p in d["pairs"]), default=0)
            if mc:
                mcs.setdefault(d["mint"], []).append((d["cp"], mc))
    for m, xs in mcs.items():
        xs.sort()
        lo = xs[0][1]
        for _, mc in xs[1:]:
            if mc >= 2 * lo:
                cands.add(m)
                break
            lo = min(lo, mc)
    return cands & set(creates)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    mode = sys.argv[1] if len(sys.argv) > 1 else "400"
    min_age_h = float(sys.argv[2]) if len(sys.argv) > 2 else 3
    creates, migrated = load_events()
    now = time.time()
    old = [d for d in creates.values() if now - d["ts"] >= min_age_h * 3600]
    pool = [d for d in old if (d.get("solAmount") or 0) < 80]     # creator bought the whole curve = instant grad
    print(f"left out {len(old) - len(pool)} instant-graduation launches (creator bought the whole curve)")
    if mode == "candidates":
        cands = candidate_mints(creates, migrated)
        sample = [d for d in pool if d["mint"] in cands]
        print(f"candidate mode: {len(sample)} candidates among {len(pool)} organic coins; the other "
              f"{len(pool) - len(sample)} count as 'did not run' -> divide hits by {len(pool)} for the base rate")
    else:
        random.seed(7)
        sample = random.sample(pool, min(int(mode), len(pool)))
    print(f"{len(creates)} coins recorded, {len(pool)} at least {min_age_h} h old, sampling {len(sample)}; "
          f"{len(migrated & set(creates))} of the recorded coins graduated so far")
    s = requests.Session()
    pause = os.path.join(ROOT, "spike", "pause_trades")   # the recorder's trade capture waits while this exists
    open(pause, "w").close()
    try:
        run(s, sample, now)
    finally:
        os.remove(pause)


def run(s, sample, now):
    res = {t: [] for t in MOMENTS}
    ages, fails = [], 0
    out = open(os.path.join(ROOT, "data", f"base_rate_{time.strftime('%Y%m%d_%H%M')}.csv"), "w")
    out.write("mint,created,moment_min,entry_sol,max_high_sol,secs_to_10x\n")
    for i, d in enumerate(sample):
        try:
            rows = candles(s, d["mint"], d["ts"])
        except Exception as e:  # noqa: BLE001
            fails += 1
            print("  fail", d["mint"], type(e).__name__, str(e)[:80])
            continue
        ages.append((now - d["ts"]) / 3600)
        for t in MOMENTS:
            o = outcome(rows, d["ts"], t)
            if o:
                res[t].append(o)
                out.write(f"{d['mint']},{d['ts']:.0f},{t},{o[0]:.6g},{o[1]:.6g},{'' if o[2] is None else round(o[2])}\n")
        time.sleep(3.0)                              # <= 20/min (the recorder's trade capture is paused meanwhile)
    out.close()
    print(f"downloaded {len(ages)} (fails {fails}); median coin age {statistics.median(ages):.1f} h")
    print("moment  alertable  " + "  ".join(f"{m:>3}x" for m in MULTS) + "   median time to 10x")
    for t in MOMENTS:
        rs = res[t]
        if not rs:
            continue
        shares = [sum(1 for e, hi, _ in rs if hi >= m * e) / len(rs) * 100 for m in MULTS]
        t10 = [x for _, _, x in rs if x is not None]
        med = f"{statistics.median(t10) / 60:.0f} min" if t10 else "-"
        print(f"{t:>4} min  {len(rs):>8}  " + "  ".join(f"{p:4.1f}%" for p in shares) + f"   {med} (n={len(t10)})")


if __name__ == "__main__":
    main()
