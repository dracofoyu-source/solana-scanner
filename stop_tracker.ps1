# Stops the tracker cleanly: it saves everything buffered, then exits. Forces it only after 30 s,
# and only if that process really is the tracker (never another program that reused the pid).
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$data = if ($env:TRACKER_DATA) { $env:TRACKER_DATA } else { Join-Path $root "data\v1" }

function Get-TrackerProcess($procId) {
    $p = Get-CimInstance Win32_Process -Filter "ProcessId=$procId" -ErrorAction SilentlyContinue
    if ($p -and $p.CommandLine -like "*tracker.main*") { return $p }
    return $null
}

$pidFile = Join-Path $data "tracker.pid"
if (-not (Test-Path $pidFile)) { "not running (no pid file)"; exit 0 }
$id = [int](Get-Content $pidFile)
if (-not (Get-TrackerProcess $id)) { Remove-Item $pidFile; "not running (stale pid file removed)"; exit 0 }
$stop = Join-Path $data "STOP"
New-Item -ItemType File -Force $stop | Out-Null
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 1
    if (-not (Get-TrackerProcess $id)) { "stopped cleanly"; exit 0 }
}
if (Get-TrackerProcess $id) { Stop-Process -Id $id -Force; "forced stop (it did not exit within 30 s)" }
if (Test-Path $stop) { Remove-Item $stop }
