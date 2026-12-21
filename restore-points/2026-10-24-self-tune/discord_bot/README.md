# Candle's Discord bot: setting it up (one time, about 15 minutes)

The bot runs on your PC next to the tracker. It only reads the tracker and posts in Discord: it never trades and never
touches money. Claude never sees your bot token; you paste it into a file yourself.

## 1. Create the bot (Discord's developer page)
1. Open https://discord.com/developers/applications and sign in with your Discord account.
2. Click **New Application**, name it (e.g. "Candle"), tick the box and click **Create**.
3. Left menu: **Bot**.
   - Under **Privileged Gateway Intents**, switch ON **Message Content Intent** and click **Save Changes**. The bot
     needs it to see coin addresses in messages.
   - Switch OFF **Public Bot** and save: otherwise anyone could add your bot to their own server.
   - Click **Reset Token**, then **Copy**. This is the bot's password: never share it, never post it anywhere.
4. On your PC, make the folder `solana-scanner\discord_bot\secrets` and in it a text file `token.txt`. Paste the token
   as its only line and save. (This folder is never uploaded or shared.)

## 2. Invite the bot to your server
1. Left menu: **OAuth2** -> **URL Generator**.
2. Scopes: tick **bot**.
3. Bot permissions: tick **View Channels**, **Send Messages**, **Embed Links**, **Read Message History**,
   **Manage Messages** (to remove coin addresses posted outside #coin-scan) and **Pin Messages** (to pin the two
   notes).
4. Open the URL at the bottom, choose your Candle server and click **Authorize**.

## 3. Channels and the Premium role (in your Discord server)
- `#basic`: everyone can read; only the bot can post. (Channel settings -> Permissions -> @everyone: Send Messages
  off; the bot: Send Messages on.)
- `#premium`: visible only to the **Premium** role; only the bot can post.
- `#coin-scan`: everyone can post. Members paste coin addresses here and the bot answers.
- Role **Premium**: give it by hand to paying members for now. Automatic linking comes later, with Candle accounts.
- For the dry run, also two private channels only you can see: `#bot-test` and `#bot-test-guard`.
- Your admin / mod roles: the bot never removes their messages. Put their exact names in `exempt_roles` below.

## 3b. The ✅ gate (optional): new members click a checkmark to unlock the server
The bot posts a "Welcome -- press ✅ to verify" message in your rules channel with a ✅ under it. Clicking the ✅ gives
the person a role (e.g. `member`); removing the ✅ takes it away. If your PC or the bot was off, the bot gives the role
at its next start to everyone who clicked meanwhile.
1. **Server Settings -> Roles -> the bot's role** (e.g. "Candled BOT"): switch ON **Manage Roles**. Then drag the bot's
   role ABOVE the role it gives in the role list -- Discord only lets a bot give roles below its own.
2. The role's name must be unique: if two roles share the name (e.g. two `member` roles), rename one.
3. **The rules channel:** let the bot **Send Messages** and **Add Reactions** there (it places the first ✅); everyone
   keeps **View Channel** and **Read Message History** so they can see the message and click the ✅.
4. **Lock the rest:** Server Settings -> Roles -> **@everyone**: switch OFF **View Channels**; on the role the ✅ gives:
   switch ON **View Channels**. A channel that has its own green tick for @everyone stays visible to everyone.
5. In the settings file below, add `"verify": {"channel": "rules", "role": "member"}` (your names). Leave it out and
   there is no gate.
- The gate runs in its real channel even during the dry run (it only gives a role; owner's choice, 16 Oct).
- **To take someone's access away, remove their ✅** (on the message: right-click the ✅ -> Reactions -> remove them).
  Taking only the role away doesn't last: at its next start the bot gives it back to everyone whose ✅ is still there.
- If the message is deleted or its reactions are cleared, the bot puts it (and its ✅) back by itself.
- Safety: the gate refuses to give the Premium role, an exempt role, or any role with admin / moderator powers.

## 3c. The coin cards, result tracking and /stats
- Running-now posts are a SHORT card (owner, 20 Oct): the coin's address as the message text, then the name, ticker and
  a 1-10 rating (Weak 1-3 / OK 4-7 / Good 8-9 / Strong 10) and a few lines: MC · liquidity · age, launch bundles,
  holders · top 10 · dev, 1 h change · 1 h volume, safety (✅, or ⚠ on what fails), and up to 4 risk flags.
  #coin-scan replies stay fuller (market, buying pressure, safety, bundles, risk flags, Candle tracker facts, buy size).
- The rating (score.py `rating`) is fitted on past callouts' real outcomes (research/callouts/rating_fit.py): bigger
  market cap, a younger coin, calmer 1 h volume vs market cap and fewer holders rate higher. Held out on newer posts,
  dumps (-50% before +50%) fell band by band (Weak 51% -> Strong 25%); the old 0-100 score showed no order.
- Launch bundles: how much of the supply the coin's first 3 blocks bought (discord_bot/bundles.py, about one call per
  coin, its own budget of 2 calls a minute). Since 20 Oct (owner: "Warn only") a coin at 50% or more is posted with a
  red line; `BUNDLE_SKIP = True` in core.py leaves such coins out again (log "skipped MINT: launch bundles 62% of
  supply", not looked at again for a day). If the launch can't be measured (3 failed rounds, or 6 rounds without
  budget), the coin is posted with "couldn't check" -- trouble at the source never stops the calls.
- Crowded coins (watch only): a coin with 145+ holders at the call is logged "would skip MINT: crowded (N holders)" but
  still posted, until `CROWD_SKIP = True` in core.py (research/callouts: such calls dumped first more often). Every post
  also logs "holders MINT: N (rugcheck)" so the cut can be set on live counts.
- Unbacked prices: a coin still on the launch curve whose 1 h volume is under 20% of its market cap is NOT posted
  (log "skipped MINT: price not backed by trading (1h vol $X vs MC $Y)", not looked at again for a day;
  `UNBACKED_SKIP` in core.py). A #coin-scan reply for such a coin gets "Price barely traded" and at most a Weak rating.
- The bot follows each of its posts for 24 h (market cap checked every 5 minutes) and shows the change ON the post, no
  replies (owner, 23 Oct): the card's first line becomes "MC $33.0K → $16.5K (-50%) · Liq ... · Age ...", edited when
  the MC moved 10% since it was last written, at 2x / 3x / 5x / 10x and -50% ("best 2.4x" once it reached 2x), and a
  last time at 24 h ("at 24 h"). At most 20 edits a round (Discord's edit limit); the rest wait for their next check.
- `/stats` (anyone, private answer): the whole record for the last 7 days, all time and per score band, losses
  included. If the log says it "couldn't add the /stats command": in the developer page, OAuth2 -> URL Generator, tick
  **bot** and **applications.commands**, open the link and authorize the bot in your server again (nothing is lost).

## 3d. The honeypot (optional): posting there gets you kicked
Spam bots post in every channel they can see. The bot posts one warning in the honeypot channel; anyone who still posts
there has the message removed and is kicked from the server (they can rejoin with an invite). Never kicked: the
server owner, the exempt roles, bots and webhooks. Works in the real channel also during the dry run.
- Settings: `"honeypot": "🍯honeypot"` (the exact name, copied from Discord; renaming it later is fine, see 4).
- The bot needs **Kick Members**, and can only kick people whose highest role is BELOW the bot's role in Server
  Settings -> Roles (a refused kick is logged, the message is still removed).

## 4. Settings file
Copy `discord_bot\config.example.json` to `discord_bot\config.json`, then change the names to match your server
EXACTLY, emojis and dashes included (channel names without the #). `guild` can stay empty while the bot is in only
your server.
- At start the bot writes a checklist to `data\discord\bot.out` ("channels basic=ok ...").
- Renamed a channel in Discord? The bot keeps using it: it remembers each channel's id (Discord never changes it) the
  first time the name in config.json matches. The checklist then says `=renamed` and the log asks you to put the new
  name in config.json. Only a channel that is gone (deleted), or a name in config.json that never matched, switches
  that feature OFF, with a "SETUP PROBLEM" line in the log.
- Renamed a role (`premium_role`, `exempt_roles`, the ✅ gate's role)? Same: the bot remembers each role's id and keeps
  using it (checklist "roles ... =renamed"; mods stay exempt, the ✅ gate stays on), and the log asks you to put the
  new name in config.json. A deleted role, or a name that never matched, gives a "SETUP PROBLEM" line: then mods are
  NOT exempt, or the ✅ gate is OFF. The gate's safety checks still apply to a renamed role.
- If it can't find your scan channel, scanning and the address guard stay OFF until the name is fixed. That way it
  never removes addresses in the wrong place.

## 5. Check, dry run, then live
In PowerShell, in the `solana-scanner` folder:
- `python -m discord_bot --check`: every line should say [ok].
- Dry run: `powershell -ExecutionPolicy Bypass -File start_discord.ps1 -TestChannel`. It posts and scans ONLY in
  `#bot-test`, and removes coin addresses ONLY in `#bot-test-guard`. Your real channels are not touched.
  - To see the guard work, post a coin address in `#bot-test-guard` from a SECOND Discord account that is not an
    admin or mod (let it see that channel). The server owner and the exempt roles are never removed.
  - On your phone, check that the coin address in a post can be copied (the bare address alone is the message text above each card and each #coin-scan reply: long-press, Copy Text). On a computer, the "Contract address" box inside the card (back in the post card since 23 Oct) is the one to click / select.
- When the dry run looks right: `powershell -ExecutionPolicy Bypass -File stop_discord.ps1`, then
  `powershell -ExecutionPolicy Bypass -File start_discord.ps1` (live).
- Logs: `data\discord\bot.out` (a status line every 10 minutes) and `data\discord\bot.err`.
