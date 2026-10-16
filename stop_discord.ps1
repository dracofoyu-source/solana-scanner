# Stops Candle's Discord bot: it closes its Discord connection and exits. Forced only after 30 s, and only if that
# process really is the bot (never another program that reused the pid).
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$data = Join-Path $root "data\discord"

function Get-BotProcess($procId) {
    $p = Get-CimInstance Win32_Process -Filter "ProcessId=$procId" -ErrorAction SilentlyContinue
    if ($p -and $p.CommandLine -like "*discord_bot*") { return $p }
    return $null
}

$pidFile = Join-Path $data "bot.pid"
if (-not (Test-Path $pidFile)) { "not running (no pid file)"; exit 0 }
$id = [int](Get-Content $pidFile)
if (-not (Get-BotProcess $id)) { Remove-Item $pidFile; "not running (stale pid file removed)"; exit 0 }
$stop = Join-Path $data "STOP"
New-Item -ItemType File -Force $stop | Out-Null
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 1
    if (-not (Get-BotProcess $id)) { "stopped cleanly"; exit 0 }
}
if (Get-BotProcess $id) { Stop-Process -Id $id -Force; "forced stop (it did not exit within 30 s)" }
if (Test-Path $stop) { Remove-Item $stop }
if (Test-Path $pidFile) { Remove-Item $pidFile }
