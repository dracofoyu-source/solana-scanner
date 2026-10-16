# Candle's Discord bot: setting it up (one time, about 15 minutes)

The bot runs on your PC next to the tracker. It only reads the tracker and posts in Discord: it never trades and never
touches money. Claude never sees your bot token; you paste it into a file yourself.

## 1. Create the bot (Discord's developer page)
1. Open https://discord.com/developers/applications and sign in with your Discord account.
2. Click **New Application**, name it (e.g. "Candle"), tick the box and click **Create**.
3. Left menu: **Bot**.
   - Under **Privileged Gateway Intents**, switch ON **Message Content Intent** and click **Save Changes**. The bot
     needs it to see coin addresses in messages.
   - Click **Reset Token**, then **Copy**. This is the bot's password: never share it, never post it anywhere.
4. On your PC, make the folder `solana-scanner\discord_bot\secrets` and in it a text file `token.txt`. Paste the token
   as its only line and save. (This folder is never uploaded or shared.)

## 2. Invite the bot to your server
1. Left menu: **OAuth2** -> **URL Generator**.
2. Scopes: tick **bot**.
3. Bot permissions: tick **View Channels**, **Send Messages**, **Embed Links**, **Read Message History** and
   **Manage Messages**. The last one lets it remove coin addresses posted outside #coin-scan.
4. Open the URL at the bottom, choose your Candle server and click **Authorize**.

## 3. Channels and the Premium role (in your Discord server)
- `#basic`: everyone can read; only the bot can post. (Channel settings -> Permissions -> @everyone: Send Messages
  off; the bot: Send Messages on.)
- `#premium`: visible only to the **Premium** role; only the bot can post.
- `#coin-scan`: everyone can post. Members paste coin addresses here and the bot answers.
- Role **Premium**: give it by hand to paying members for now. Automatic linking comes later, with Candle accounts.
- For the dry run, also two private channels only you can see: `#bot-test` and `#bot-test-guard`.
- Your admin / mod roles: the bot never removes their messages. Put their exact names in `exempt_roles` below.

## 4. Settings file
Copy `discord_bot\config.example.json` to `discord_bot\config.json`, then change the names to match your server
(channel names without the #). `guild` can stay empty while the bot is in only your server.

## 5. Check, dry run, then live
In PowerShell, in the `solana-scanner` folder:
- `python -m discord_bot --check`: every line should say [ok].
- Dry run: `powershell -ExecutionPolicy Bypass -File start_discord.ps1 -TestChannel`. It posts and scans ONLY in
  `#bot-test`, and removes coin addresses ONLY in `#bot-test-guard`. Your real channels are not touched.
- When the dry run looks right: `powershell -ExecutionPolicy Bypass -File stop_discord.ps1`, then
  `powershell -ExecutionPolicy Bypass -File start_discord.ps1` (live).
- Logs: `data\discord\bot.out` (a status line every 10 minutes) and `data\discord\bot.err`.
