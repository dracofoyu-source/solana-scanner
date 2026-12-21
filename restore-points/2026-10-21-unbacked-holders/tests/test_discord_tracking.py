"""Result tracking and /stats (discord_bot/tracking.py, state.py's tracked table, sources.PriceClient, Runner.track):
milestones once each, the -50% drop, the 24 h result, honest stats over every post."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import tempfile
from tests._t import run
from discord_bot import texts, tracking
from discord_bot.sources import PriceClient
from discord_bot.state import State

T = 1_800_000_000.0
DAY = 86400


def row(**kw):
    r = {"message_id": "m1", "mint": "MINT1", "channel": "50", "posted": T, "ref_px": 1.0, "ref_mc": 10000.0,
         "score": 80, "band": "STRONG", "hit": "", "best": None, "last": None, "final": None, "done": 0, "checked": 0}
    r.update(kw)
    return r


def apply(r, px, now):
    updates, replies = tracking.check(r, px, now)
    r.update(updates)
    return replies


def test_milestones_once_each():
    r = row()
    assert apply(r, 1.5, T + 300) == []
    up = apply(r, 2.1, T + 600)
    assert len(up) == 1 and "2x" in up[0] and "MC $10.0K → $21.0K" in up[0]       # market cap, not price
    assert apply(r, 2.5, T + 900) == []                                       # 2x only once
    jump = apply(r, 6.0, T + 1200)                                            # jumps past 3x and 5x: one reply
    assert len(jump) == 1 and "5x" in jump[0] and set(r["hit"].split(",")) == {"2", "3", "5"}
    down = apply(r, 0.4, T + 1500)
    assert len(down) == 1 and "Down 50%" in down[0] and "MC $10.0K → $4.0K" in down[0] and apply(r, 0.3, T + 1800) == []
    assert r["best"] == 6.0 and r["last"] == 0.3 and not r["done"]
    no_mc = row(ref_mc=None)                                                  # MC unknown at the post: prices
    assert apply(no_mc, 0.4, T + 300) == ["📉 **Down 50%** since this post."]   # never a price


def test_day_result():
    r = row()
    apply(r, 1.4, T + 300)
    final = apply(r, 0.38, T + DAY)
    assert r["done"] == 1 and abs(r["final"] - 0.38) < 1e-9
    assert len(final) == 2 and "Down 50%" in final[0] and "24 h result: -62%" in final[1] and "+40%" in final[1]
    gone = row(last=0.7, best=1.2)
    reply = apply(gone, None, T + DAY + 5)                                    # no price at 24 h: last one seen
    assert gone["done"] == 1 and abs(gone["final"] - 0.7) < 1e-9
    assert "-30%" in reply[0] and "last market cap seen" in reply[0]
    never = row()
    assert "no market data" in apply(never, None, T + DAY)[0] and never["final"] is None


def test_late_check_after_the_bot_was_off():
    r = row()
    apply(r, 1.3, T + 3600)                                                  # seen in time: +30%
    late = apply(r, 8.0, T + 3 * DAY)                                         # PC asleep; first check 3 days later
    assert len(late) == 1 and "5x" not in late[0] and "8x" not in late[0]     # no milestone from a stale price
    assert "+30%" in late[0] and "offline" in late[0] and r["late"] == 1 and abs(r["final"] - 1.3) < 1e-9
    assert set((r["hit"] or "").split(",")) <= {""} and r["best"] == 1.3
    ok = row()
    apply(ok, 1.1, T + 600)
    on_time = apply(ok, 0.7, T + DAY + 60)                                    # a minute late is still the 24 h result
    assert "-30%" in on_time[-1] and "offline" not in on_time[-1] and not ok.get("late")


def test_stats_counts_every_post():
    rows = [row(message_id="a", band="STRONG", hit="2,3", final=1.5, done=1),
            row(message_id="b", band="STRONG", hit="-50", final=0.2, done=1),
            row(message_id="c", band="WEAK", hit="2,3,5,-50", final=0.4, done=1),
            row(message_id="d", band="MIXED", hit="", final=None, done=1),                    # no price left
            row(message_id="e", band="STRONG", hit="2", done=0, posted=T + 5 * DAY),           # still open
            row(message_id="f", band="WEAK", hit="", final=0.9, done=1, posted=T - 30 * DAY)]  # older than a week
    st = tracking.stats(rows, T + 6 * DAY)
    a = st["all"]
    assert (a["posts"], a["finished"], a["open"]) == (6, 5, 1)
    assert (a["x2"], a["x5"], a["x10"], a["drop50"]) == (40, 20, 0, 40)      # shares of the 5 finished posts
    assert a["median"] == -35.0 and a["no_price"] == 1                        # finals -80 -60 -10 +50 -> median -35
    assert st["week"]["posts"] == 5 and st["bands"]["STRONG"]["posts"] == 3
    card = texts.stats_card(st)
    body = " ".join(v for _, v in card["fields"]) + card["description"]
    assert "losses included" in body and "every 5 minutes" in body and "still inside their first 24 h" in body
    assert "(of 4 with a market cap)" in body                                 # the median says what it leaves out
    assert "price" not in body.lower()                                        # market cap only (owner, 16 Oct)
    late = tracking.stats(rows + [row(message_id="g", final=1.2, done=1, late=1)], T + 6 * DAY)
    assert "1 finished while the bot was off" in " ".join(v for _, v in texts.stats_card(late)["fields"])
    empty = texts.stats_card(tracking.stats([], T))
    assert "No finished posts yet" in " ".join(v for _, v in empty["fields"])


def test_state_tracked_table():
    s = State(pathlib.Path(tempfile.mkdtemp()) / "state.db")
    s.add_tracked("m1", "MINT1", "50", T, 1.0, 10000.0, 80, "STRONG")
    s.add_tracked("m2", "MINT2", "50", T + 1, 2.0, 20000.0, None, "PARTIAL")
    s.update_tracked("m1", checked=T + 300, hit="2", best=2.1, last=2.1)
    act = s.active_tracked()
    assert [r["message_id"] for r in act] == ["m2", "m1"]                     # least recently checked first
    s.update_tracked("m2", done=1, final=0.5, checked=T + 600)
    assert [r["message_id"] for r in s.active_tracked()] == ["m1"] and len(s.all_tracked()) == 2
    assert s.all_tracked()[0]["hit"] == "2"


class Resp:
    def __init__(self, status=200, data=None):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


class Session:
    def __init__(self, answer):
        self.answer, self.urls = answer, []

    def get(self, url, timeout=None):
        self.urls.append(url)
        return self.answer


def pair(mint, px, vol=1000):
    return {"baseToken": {"address": mint}, "priceUsd": str(px), "volume": {"h1": vol}}


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class Batch:
    """Answers a batched DexScreener call with a price for every coin in the URL."""
    def __init__(self):
        self.calls = 0

    def get(self, url, timeout=None):
        self.calls += 1
        mints = url.rsplit("/", 1)[1].split(",")
        return Resp(200, [pair(m, 1.0) for m in mints])


def test_tracking_keeps_pace_with_400_posts():
    from discord_bot.core import Runner
    from discord_bot.config import Config
    conf = Config(channels={"basic": "b", "premium": "p", "coin_scan": "s"}, premium_role="P")
    clock = Clock()
    s = State(pathlib.Path(tempfile.mkdtemp()) / "state.db")
    r = Runner(conf, s, None, None, prices=PriceClient(session=Batch(), clock=clock))
    for i in range(400):
        s.add_tracked(f"m{i}", f"MINT{i}", "b", T, 1.0, 1e4, 60, "MIXED")
    for minute in range(5):                                                   # one bot round a minute
        clock.t = minute * 60.0
        r.track(T + minute * 60)
    checked = [x["checked"] for x in s.active_tracked()]
    assert all(c > 0 for c in checked)                                        # every post checked within 5 minutes
    calls = r.prices.session.calls
    clock.t = 300.0
    r.track(T + 299)
    assert r.prices.session.calls == calls                                   # nothing is checked twice inside 5 min


def test_odd_api_data_never_crashes():
    pc = PriceClient(session=Session(Resp(200, [None, "x", {"baseToken": None}, pair("A", float("inf")),
                                                pair("B", float("nan")), pair("C", 0.5)])), clock=Clock())
    assert pc.prices(["A", "B", "C"]) == {"C": 0.5}


def test_price_client_batches():
    s = Session(Resp(200, [pair("A", 1.5, 10), pair("A", 1.7, 999), pair("B", 0.2), {"baseToken": {"address": "X"}}]))
    pc = PriceClient(session=s, clock=Clock())
    assert pc.prices(["A", "B", "C"]) == {"A": 1.7, "B": 0.2}                # busiest pair; unknown coins left out
    assert s.urls[0].endswith("A,B,C")
    assert PriceClient(session=Session(Resp(429, None)), clock=Clock()).prices(["A"]) is None
    try:
        pc.prices([str(i) for i in range(31)])
        raise AssertionError("more than 30")
    except ValueError:
        pass


if __name__ == "__main__": run(globals())
