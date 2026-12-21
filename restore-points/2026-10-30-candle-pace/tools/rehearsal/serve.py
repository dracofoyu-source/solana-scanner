"""Serves the rehearsal (made-up DEMO ideas on a copy of 16 Oct coins) with the tracker's REAL API code on
127.0.0.1:8791, and a test copy of the Candle dashboard (candle-radar worktree) on 127.0.0.1:8793 whose Radar tab reads
it. Also builds the extension pop-up stand-in (see below). Nothing here touches the real tracker or bot.
usage: serve.py REPO DEMO_DIR DASH_DIR STATE_DIR"""
import importlib.util
import json
import sys
import threading
import urllib.request
from pathlib import Path

repo, demo, dash_dir, state = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
sys.path.insert(0, str(repo))
from tracker.api import make_server                                    # noqa: E402

api = make_server(demo / "v1" / "tracker.db", 8791,
                  live_status=lambda: {"on": True, "ideas": len(json.loads((demo / "lab" / "live.json").read_text())["tries"]),
                                       "text": "REHEARSAL: made-up DEMO ideas on a copy of 16 Oct coins"})
threading.Thread(target=api.serve_forever, daemon=True).start()


def get(path):
    with urllib.request.urlopen("http://127.0.0.1:8791" + path, timeout=10) as r:
        return json.loads(r.read())


# the pop-up stand-in: <DEMO_DIR>/../popup = popup.html (as index.html) + the extension's own scripts + data.json;
# serve that folder with: python -m http.server 8814 --bind 127.0.0.1 --directory <it>
here = Path(__file__).resolve().parent
pop = demo.parent / "popup"
pop.mkdir(exist_ok=True)
(pop / "index.html").write_text((here / "popup.html").read_text(encoding="utf-8"), encoding="utf-8")
for name in ("card.js", "format.js", "notify.js", "popup.js"):
    (pop / name).write_text((repo / "extension" / name).read_text(encoding="utf-8"), encoding="utf-8")
(pop / "data.json").write_text(json.dumps(
    {"status": get("/api/status"), "alerts": get("/api/alerts?limit=5"), "scorecard": get("/api/scorecard")}),
    encoding="utf-8")

spec = importlib.util.spec_from_file_location("dashboard", dash_dir / "dashboard.py")
dash = importlib.util.module_from_spec(spec)
sys.modules["dashboard"] = dash
sys.path.insert(0, str(dash_dir))
spec.loader.exec_module(dash)
dash.DashboardHandler.radar_api = "http://127.0.0.1:8791"
sys.argv = ["dashboard.py", "--no-browser", "--port", "8793", "--state-file", str(state / "paper_state.json"),
            "--log-file", str(state / "trade_log.csv")]
dash.main()
