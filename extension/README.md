# Runner Tracker extension (local, watch-only)

Shows what your Solana runner tracker knows about the coin page you're on (pump.fun and GMGN), and whether the
tracker is running. It never trades, has no buy/sell buttons, and only talks to the tracker on your own PC
(127.0.0.1:8790). No predictions yet -- the tracker is still collecting data.

## Install (once)
1. Open Chrome (or Edge) and go to `chrome://extensions` (Edge: `edge://extensions`).
2. Turn on **Developer mode** (top right in Chrome, left side in Edge).
3. Click **Load unpacked** and choose this folder:
   `C:\Users\sai\Claude Workspace\solana-scanner\extension`
4. Optional: click the puzzle-piece icon in the toolbar and pin **Runner Tracker**.

Open any coin on pump.fun (`pump.fun/coin/...`) or GMGN (`gmgn.ai/sol/token/...`): a Candle-style card appears in the
bottom-right corner -- the coin, its age, four tiles (busiest 5 minutes, trades saved, snapshots, graduated) and a
coloured 24 h grade badge (teal = ran 10x, grey = no 10x, orange = waiting; a pink tag marks copycat instant coins).
Click its header to fold it to a slim bar.

The toolbar button shows the tracker's status and a **Running now** list: today's coins with the biggest rise over
the last hour (at least +20%, $10K+ market cap, $2K+ traded in the hour), with fresh DexScreener prices (at most
once a minute). Each row has the full contract address (Copy CA) and pump.fun / GMGN links. These coins are
**already moving -- not a prediction**; most coins that are already up give the rise back.

## After an update
Go back to `chrome://extensions` and click the round-arrow **Reload** button on Runner Tracker, then refresh any
open coin pages.

## Remove
`chrome://extensions` -> Runner Tracker -> **Remove**. Nothing else on your PC changes.

## If the box says "Tracker not running"
Start the tracker with `start_tracker.ps1` in the `solana-scanner` folder (or ask Claude). The box recovers by
itself within 30 seconds.
