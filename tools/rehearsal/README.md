# Stage 3 rehearsal (made-up ideas, copy of real coins)

Shows the live-alert chain working before any real idea is live: made-up "DEMO" ideas run on a COPY of recorded
coins through the real live code (Store events -> LiveRunner -> AlertBook), the real grader (the tracker's saved
candles) and the real API, read by a test copy of the Candle dashboard's Radar tab and a stand-in of the extension
pop-up. Read-only on `data/v1` (sqlite backup + file copies), no network, never `data/lab`, separate ports.
The DEMO ideas are NOT tested ideas: their numbers mean nothing. Built 17 Oct 2026 (stage 3 step 10).

1. `python -X utf8 tools/rehearsal/rehearsal.py <repo> <out> 2026-10-16T00:00 5`
   (copies the data once into `<out>/real`, replays 5 h from that UTC time into `<out>/demo`, grades what it can).
   Pick a window that ended more than ~26 h ago, so its coins have their 24 h prices saved.
2. `python -X utf8 tools/rehearsal/serve.py <repo> <out>/demo <candle dashboard folder> <folder with a copy of
   paper_state.json + trade_log.csv>` -> the rehearsal API on 127.0.0.1:8791, the test dashboard on
   127.0.0.1:8793 (open `#radar`), and the pop-up stand-in in `<out>/popup`.
3. `python -m http.server 8814 --bind 127.0.0.1 --directory <out>/popup` -> the pop-up at 127.0.0.1:8814.
