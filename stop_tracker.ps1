# Stops the tracker cleanly: it saves everything buffered, then exits. Forces it only after 30 s.
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$data = if ($env:TRACKER_DATA) { $env:TRACKER_DATA } else { Join-Path $root "data\v1" }
$pidFile = Join-Path $data "tracker.pid"
if (-not (Test-Path $pidFile)) { "not running (no pid file)"; exit 0 }
$id = [int](Get-Content $pidFile)
if (-not (Get-Process -Id $id -ErrorAction SilentlyContinue)) { "not running"; exit 0 }
New-Item -ItemType File -Force (Join-Path $data "STOP") | Out-Null
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 1
    if (-not (Get-Process -Id $id -ErrorAction SilentlyContinue)) { "stopped cleanly"; exit 0 }
}
Stop-Process -Id $id -Force
"forced stop (it did not exit within 30 s)"
