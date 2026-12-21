import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import json
import tempfile
from tests._t import run
from tracker.alerts import AlertBook
from tracker.scorecard import PROVEN_MIN, build, judge, load, lottery, luck_p, text

T0 = 1792200000.0
BASE = 1 / 350


def alert(i, runner, mint=None, try_id="H10a@T2", p24=0.2, graded=True, note=None):
    a = {"id": i, "mint": mint or f"M{i}", "try_id": try_id, "freeze_id": "F1", "moment_min": 2,
         "created": T0 + 600 * i, "alert_ts": T0 + 600 * i + 125, "sol_usd": 150.0, "graded_ts": None, "runner": None,
         "entry_sol": None, "p24_x": None, "mins_to_10x": None, "grade_note": note}
    if graded:
        a.update(graded_ts=a["alert_ts"] + 90000, runner=runner, entry_sol=3e-8, p24_x=3.0 if runner else p24,
                 mins_to_10x=40.0 if runner else None)
    return a


def test_luck_and_lottery():
    assert luck_p(100, 0, BASE) == 1.0
    assert luck_p(200, 15, BASE) < 1e-6                          # 15 runners in 200 at 1 in 350: no luck
    assert 0.3 < luck_p(350, 1, BASE) < 0.7
    assert lottery([400, 380, -50, -50, -50]) is True and lottery([100, 100, 100, 100]) is False


def test_nothing_live_says_so():
    card = build([], None, {})
    assert card["status"] == "Nothing has passed the bar yet" and text(card).endswith("no alerts.")


def test_unproven_until_200_graded():
    alerts = [alert(i, 1 if i % 10 == 0 else 0) for i in range(150)]
    card = build(alerts, {"freeze": "F1", "tries": ["H10a@T2"]}, {"F1": {"H10a@T2": {"learn": {"base": BASE}}}})
    idea = card["ideas"][0]
    assert card["status"] == "Unproven" and idea["status"] == "Unproven" and "150/200" in idea["why"]
    assert "too early to judge" in idea["why"] and "too early to judge" in text(card)
    assert idea["all"]["runners"] == 15 and abs(idea["all"]["hit"] - 0.1) < 1e-9


def test_proven_then_back_to_unproven_when_the_latest_200_fall_short():
    good = [alert(i, 1 if i % 10 == 0 else 0, p24=1.0) for i in range(PROVEN_MIN)]   # losers ~break even
    live, fr = {"freeze": "F1", "tries": ["H10a@T2"]}, {"F1": {"H10a@T2": {"learn": {"base": BASE}}}}
    card = build(good, live, fr)
    assert card["status"] == "Proven" and card["ideas"][0]["all"]["paper_usd"] > 0
    idea = card["ideas"][0]                                       # at exactly 200: two separate halves were judged
    assert idea["older"]["graded"] == idea["newer"]["graded"] == PROVEN_MIN // 2
    bad = good + [alert(PROVEN_MIN + i, 0, p24=0.01) for i in range(PROVEN_MIN)]   # 200 more, none ran
    card2 = build(bad, live, fr)
    assert card2["status"] == "Unproven" and "below the bar" in card2["ideas"][0]["why"]
    assert card2["ideas"][0]["latest"]["runners"] == 0


def test_the_bar_parts():
    two_coins = [alert(i, 1, mint="A" if i % 2 else "B") for i in range(10)] + [alert(100 + i, 0) for i in range(30)]
    j = judge(two_coins, BASE)
    assert "fewer than 3 different winning coins" in j["fails"]
    losers = [alert(i, 1 if i == 0 else 0, p24=0.0) for i in range(40)]
    assert "the paper test loses money" in judge(losers, BASE)["fails"]
    no_data = [alert(i, None, graded=False) for i in range(3)]
    for a in no_data:
        a["graded_ts"], a["grade_note"] = a["alert_ts"] + 300000, "no price data"
    j2 = judge(no_data, BASE)
    assert j2["graded"] == 0 and j2["no_price_data"] == 3 and j2["paper_usd"] == -150.0   # counted as $50 lost each
    na = [alert(0, None, graded=False, note="not alertable")]
    na[0]["graded_ts"] = 1.0
    assert judge(na, BASE)["no_price_data"] == 0 and judge(na, BASE)["not_alertable"] == 1


def test_freezes_are_never_mixed():
    old = [alert(i, 1 if i % 10 == 0 else 0, p24=1.0) | {"freeze_id": "F0"} for i in range(150)]
    new = [alert(1000 + i, 1 if i % 10 == 0 else 0, mint=f"M{i}", p24=1.0) for i in range(60)]   # same coins again
    fr = {"F0": {"H10a@T2": {"learn": {"base": 1 / 100}}}, "F1": {"H10a@T2": {"learn": {"base": BASE}}}}
    card = build(old + new, {"freeze": "F1", "tries": ["H10a@T2"]}, fr)
    by = {c["freeze"]: c for c in card["ideas"]}
    assert set(by) == {"F0", "F1"} and by["F1"]["live"] is True and by["F0"]["live"] is False
    assert by["F1"]["alerts"] == 60 and by["F0"]["alerts"] == 150 and card["status"] == "Unproven"
    assert by["F0"]["all"]["base"] == 1 / 100 and by["F1"]["all"]["base"] == BASE      # each against its own base
    assert card["graded_total"] == 60 and card["ideas"][0]["freeze"] == "F1"           # live ideas only, live first


def test_no_data_alerts_count_in_the_latest_200_and_luck_is_shared():
    good = [alert(i, 1 if i % 10 == 0 else 0, p24=1.0) for i in range(300)]
    gone = [alert(300 + i, None, graded=False) | {"graded_ts": T0 + 999999, "grade_note": "no price data"}
            for i in range(100)]
    card = build(good + gone, {"freeze": "F1", "tries": ["H10a@T2"]}, {"F1": {"H10a@T2": {"learn": {"base": BASE}}}})
    idea = card["ideas"][0]
    assert idea["latest"]["no_price_data"] == 100 and idea["latest"]["graded"] == 100
    assert idea["latest"]["paper_usd"] < idea["all"]["paper_usd"]
    two = build([], {"freeze": "F1", "tries": ["A", "B"]}, {})
    assert two["luck_limit"] == 0.025 and len(two["ideas"]) == 2
    many = build([], {"freeze": "F1", "tries": ["A", "B"]}, {}, luck_tries=10)      # practice: every try so far
    assert many["luck_limit"] == 0.005
    assert build([], {"freeze": "F1", "tries": ["A", "B"]}, {}, luck_tries=1)["luck_limit"] == 0.025   # never looser


def test_load_from_files_and_text_line():
    d = pathlib.Path(tempfile.mkdtemp())
    data, lab = d / "v1", d / "lab"
    lab.mkdir()
    (lab / "F1").mkdir()
    (lab / "F1" / "freeze.json").write_text(json.dumps({"tries": [{"try": "H10a@T2", "learn": {"base": BASE}}]}))
    (lab / "live.json").write_text(json.dumps({"freeze": "F1", "tries": ["H10a@T2"]}))
    book = AlertBook(data / "alerts.db")
    for i in range(30):
        a = alert(i, 1 if i % 6 == 0 else 0)
        book.add({k: a[k] for k in ("mint", "try_id", "freeze_id", "moment_min", "created", "alert_ts", "sol_usd")}
                 | {"due_ts": a["created"] + 120, "score": 0, "threshold": 0, "reasons": ["x"]})
        aid = book.recent(limit=1)[0]["id"]
        book.set_grade(aid, {"graded_ts": a["graded_ts"], "runner": a["runner"], "entry_sol": a["entry_sol"],
                             "p24_x": a["p24_x"], "mins_to_10x": a["mins_to_10x"]})
    book.close()
    card = load(data, lab, now=T0 + 600 * 29 + 200)
    assert card["status"] == "Unproven" and card["graded_total"] == 30 and card["runners_total"] == 5
    line = text(card)
    assert line.startswith("Runner radar: Unproven (1 idea(s) live") and "runners 5 (1 in 6)" in line


def test_one_in_n_never_rounds_past_the_bar():
    def line(graded, runners):
        card = build([], {"freeze": "F1", "tries": ["H10a@T2"]}, {})
        card.update(graded_total=graded, runners_total=runners)
        return text(card)
    assert "runners 2 (1 in 20.5)" in line(41, 2)                     # was "1 in 20" next to "fewer than 1 runner in 20"
    assert "runners 25 (1 in 20.1)" in line(501, 25)                  # 20.04: rounded up, never down to 20
    assert "runners 3 (1 in 20)" in line(60, 3)                       # a whole number keeps no ".0"
    assert "runners 3 (1 in 6.7)" in line(20, 3)
    assert "runners 2 (1 in 99.5)" in line(199, 2)                    # just under 100: still one decimal
    assert "runners 1 (1 in 250)" in line(250, 1) and "runners 2 (1 in 101)" in line(201, 2)   # 100 and up: whole
    assert "runners 0 (none)" in line(30, 0)


if __name__ == "__main__": run(globals())
