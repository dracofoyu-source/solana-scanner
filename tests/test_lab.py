import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import math
import pandas as pd
from tests._t import run
from tracker import lab
from tracker.synth import make_rows

DAY = 86400


def test_counted_filter():
    df = make_rows(seed=11, days=2, per_day=800)
    c = lab.counted(df)
    assert len(c) and set(c["meta_era"]) == {"v2"} and set(c["label_status"]) <= {"graded", "assumed_no"}
    assert (c["meta_weight"] >= 1).all()
    keep = (df["meta_era"] == "v2") & df["label_status"].isin(["graded", "assumed_no"]) & (df["meta_weight"] > 0)
    assert len(c) == int(keep.sum())


def test_cuts_split_by_launch_time():
    c = lab.counted(make_rows(seed=12, days=10, per_day=1500))
    k = lab.cuts(c)
    (t0, t1), (a0, a1), (b0, b1) = k["learn"], k["checkA"], k["checkB"]
    span = b1 - t0
    assert abs(span - 10 * DAY) < 600 and t1 == a0 and a1 == b0 and b1 == c["created"].max() + 1
    assert math.isclose(t1 - t0, 0.6 * span) and math.isclose(a1 - a0, 0.2 * span) and math.isclose(b1 - b0, 0.2 * span)
    parts = [lab.period(c, k[p]) for p in ("learn", "checkA", "checkB")]
    assert sum(map(len, parts)) == len(c) and not set(parts[0].index) & set(parts[1].index)
    assert math.isclose(lab.span_days(c), (c["created"].max() - c["created"].min()) / DAY)


def test_base_rate_weighted():
    rows = pd.DataFrame({"meta_weight": [10] + [1] * 10, "runner": [1] + [0] * 10})
    assert lab.base_rate(rows) == 0.5
    assert lab.base_rate(rows.iloc[0:0]) is None


def test_groups():
    c = lab.counted(make_rows(seed=13, days=1, per_day=600))
    assert (lab.group(c, "trade")["busy_by_t"] == 1).all() and len(lab.group(c, "all")) == len(c)


if __name__ == "__main__": run(globals())
