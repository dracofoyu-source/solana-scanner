# Starts Candle's Discord bot hidden in the background (watch-only: it never trades).
# Dry run first:  powershell -ExecutionPolicy Bypass -File start_discord.ps1 -TestChannel
param([switch]$TestChannel)
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
# The owner's Candle runs on the server since 19 Oct 2026: a MOVED_TO_SERVER file in this folder stops this laptop
# copy from starting again (two bots, two tunnels, double Discord posts). Delete that file only to move back.
if (Test-Path (Join-Path $root 'MOVED_TO_SERVER')) { Write-Host "Candle runs on the server now (MOVED_TO_SERVER) -- nothing started here."; exit 0 }
$data = Join-Path $root "data\discord"
New-Item -ItemType Directory -Force $data | Out-Null

function Get-BotProcess($procId) {
    # only a python process whose command line runs discord_bot counts (a reused pid could be anything)
    $p = Get-CimInstance Win32_Process -Filter "ProcessId=$procId" -ErrorAction SilentlyContinue
    if ($p -and $p.CommandLine -like "*discord_bot*") { return $p }
    return $null
}

$pidFile = Join-Path $data "bot.pid"
if (Test-Path $pidFile) {
    $old = [int](Get-Content $pidFile)
    if (Get-BotProcess $old) { "already running (pid $old)"; exit 0 }
    Remove-Item $pidFile
}
Push-Location $root
python -m discord_bot --check
$ok = $LASTEXITCODE
Pop-Location
if ($ok -ne 0) { "not started: fix the [todo] lines above (see discord_bot\README.md)"; exit 1 }
$stop = Join-Path $data "STOP"
if (Test-Path $stop) { Remove-Item $stop }
$out = Join-Path $data "bot.out"
$err = Join-Path $data "bot.err"
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
if (Test-Path $out) { Rename-Item $out "bot.$stamp.out" }
if (Test-Path $err) { Rename-Item $err "bot.$stamp.err" }
$pyArgs = @('-u', '-m', 'discord_bot')
if ($TestChannel) { $pyArgs += '--test-channel' }
Start-Process python -ArgumentList $pyArgs -WorkingDirectory $root -WindowStyle Hidden `
    -RedirectStandardOutput $out -RedirectStandardError $err
Start-Sleep -Seconds 10
Get-Content $out -TotalCount 10 -Encoding UTF8    # the bot writes UTF-8 (emoji channel names)
