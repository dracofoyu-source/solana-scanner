# Starts the Solana runner tracker hidden in the background (watch-only: it never trades).
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$data = if ($env:TRACKER_DATA) { $env:TRACKER_DATA } else { Join-Path $root "data\v1" }
New-Item -ItemType Directory -Force $data | Out-Null
$pidFile = Join-Path $data "tracker.pid"
if (Test-Path $pidFile) {
    $old = [int](Get-Content $pidFile)
    $p = Get-Process -Id $old -ErrorAction SilentlyContinue
    if ($p -and $p.ProcessName -like "python*") { "already running (pid $old)"; exit 0 }
}
$out = Join-Path $data "tracker.out"
$err = Join-Path $data "tracker.err"
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
if (Test-Path $out) { Rename-Item $out "tracker.$stamp.out" }
if (Test-Path $err) { Rename-Item $err "tracker.$stamp.err" }
Start-Process python -ArgumentList '-u', '-m', 'tracker.main' -WorkingDirectory $root -WindowStyle Hidden `
    -RedirectStandardOutput $out -RedirectStandardError $err
Start-Sleep -Seconds 8
Get-Content $out -TotalCount 10
