"""python -m callpaper run     the paper trader's loop (server only; starting it needs the owner's OK)
python -m callpaper status  print data/callpaper/status.json"""
import json
import os
import pathlib
import signal
import sys
import time

from callpaper import config as C
from callpaper.engine import Engine
from callpaper.jupiter import Jupiter
from callpaper.posts import read_posts
from callpaper.store import Store

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATUS_EVERY_S = 10


def refuse_on_laptop(platform=sys.platform):
    if platform == "win32":
        raise SystemExit("callpaper runs only on the server (every Candle part moved there on 19 Oct 2026).")


def write_status(home, status):
    tmp = home / "status.json.tmp"
    tmp.write_text(json.dumps(status, indent=1), encoding="utf-8")
    os.replace(tmp, home / "status.json")


def run():
    refuse_on_laptop()
    home = ROOT / C.HOME
    engine = Engine(Store(home), Jupiter(), time.time, log=lambda m: print(m, flush=True))
    engine.start()
    stop = []
    signal.signal(signal.SIGTERM, lambda *a: stop.append(1))
    last_poll = last_status = 0.0
    while not stop:
        now = time.time()
        if now - last_poll >= C.POLL_S:
            last_poll = now
            posts = read_posts(ROOT / C.STATE_DB, C.LIVE_CHANNEL, engine.started_at)
            if posts is not None:
                engine.offer_posts(posts)
        did = engine.step()
        if now - last_status >= STATUS_EVERY_S:
            last_status = now
            engine.heartbeat()                   # a restart moves "can't sell" clocks past the downtime (RULES 7.1)
            write_status(home, engine.status())
        time.sleep(0.2 if did else 0.5)
    write_status(home, engine.status())


def main(argv):
    if argv[:1] == ["run"]:
        run()
    elif argv[:1] == ["status"]:
        p = ROOT / C.HOME / "status.json"
        print(p.read_text(encoding="utf-8") if p.exists() else "no status yet (never started)")
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
