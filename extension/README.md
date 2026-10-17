# Runner Tracker extension (local, watch-only)

Shows what your Solana runner tracker knows about the coin page you're on (pump.fun, GMGN, Terminal and Fomo), and
whether the
tracker is running. It never trades, has no buy/sell buttons, and only talks to the tracker on your own PC
(127.0.0.1:8790). No predictions yet: alerts start only after the lab test (~23 Oct) and your choice of ideas.

## Install (once)
1. Open Chrome (or Edge) and go to `chrome://extensions` (Edge: `edge://extensions`).
2. Turn on **Developer mode** (top right in Chrome, left side in Edge).
3. Click **Load unpacked** and choose this folder:
   `C:\Users\sai\Claude Workspace\solana-scanner\extension`
4. Optional: click the puzzle-piece icon in the toolbar and pin **Runner Tracker**.

Open any coin on pump.fun (`pump.fun/coin/...`), GMGN (`gmgn.ai/sol/token/...`), Terminal
(`trade.padre.gg/trade/solana/...`) or Fomo (`fomo.family/tokens/solana/...`; Fomo shows coin pages only when you're
signed in): a Candle-style card appears in the
bottom-right corner -- the coin, its age, four tiles (busiest 5 minutes, trades saved, snapshots, graduated) and a
coloured 24 h grade badge (teal = ran 10x, grey = no 10x, orange = waiting; a pink tag marks copycat instant coins).
Click its header to fold it to a slim bar.

The toolbar button shows the tracker's status ("Recording") and a **Running now** list: of the 60 busiest coins the
tracker recorded today (20 of them chosen from coins seen busy in the last 30 minutes), those with the biggest rise
over the last hour -- at least +20%, $10K+ market cap, $2K+ traded in the hour -- re-priced from DexScreener at most
once a minute. Coins younger than an hour show their rise "since launch". The 5-minute change is shown too (pink =
falling right now). Each row has the full contract address (select it, or Copy CA -- the button says "Copy failed" if
copying didn't work) and Terminal / Fomo links (17 Oct; they were pump.fun / GMGN). These coins are **already moving -- not a prediction**.
If DexScreener doesn't answer, the list shows how old its prices are, and after 10 minutes says prices are unavailable.

## Alerts (0.4.1, 17 Oct 2026)
When an idea you chose after the lab test spots a coin, the tracker writes an **alert**. Every 30 seconds the extension
checks for new ones: the toolbar button shows how many arrived since you last opened the pop-up, and Windows shows a
notification for each one -- clicking it opens the coin on Terminal. If more than 3 arrive at once you get one summary
notification instead ("5 new alerts", or "500+ new alerts" after a very long gap); clicking the summary opens nothing,
so open the pop-up to see them. An alert first seen late (the PC was asleep, or the browser closed) says how long ago
it fired, e.g. "35 min ago". The pop-up's **Alerts** list shows the latest 5 with their 24 h grade (pending / ran 10x
/ no 10x / no price data) and the scorecard's verdict.
Each alert is judged by **its own idea**: only an idea that is **Proven** (200+ graded alerts that pass the bar) makes
its alerts say so. Every other alert is on trial -- **not a buy signal** -- even if a different idea is Proven.
Nothing is live before you choose ideas (after ~23 Oct), so until then the list says "no idea is live yet".
If the scorecard can't be read for a moment, the list says "Scorecard unavailable right now" and treats every alert as
on trial. The first check after installing only notes where the list stands: old alerts never pop up.
Windows: notifications show only if Chrome/Edge notifications are allowed in Settings -> System -> Notifications.

## After an update
Go back to `chrome://extensions` and click the round-arrow **Reload** button on Runner Tracker, then refresh any
open coin pages.

## Remove
`chrome://extensions` -> Runner Tracker -> **Remove**. Nothing else on your PC changes.

## If the box says "Tracker not running"
Start the tracker with `start_tracker.ps1` in the `solana-scanner` folder (or ask Claude). The box recovers by
itself within 30 seconds.
