# Starts the Solana runner tracker hidden in the background (watch-only: it never trades).
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
# The owner's Candle runs on the server since 19 Oct 2026: a MOVED_TO_SERVER file in this folder stops this laptop
# copy from starting again (two bots, two tunnels, double Discord posts). Delete that file only to move back.
if (Test-Path (Join-Path $root 'MOVED_TO_SERVER')) { Write-Host "Candle runs on the server now (MOVED_TO_SERVER) -- nothing started here."; exit 0 }
$data = if ($env:TRACKER_DATA) { $env:TRACKER_DATA } else { Join-Path $root "data\v1" }
New-Item -ItemType Directory -Force $data | Out-Null

function Get-TrackerProcess($procId) {
    # only a python process whose command line runs tracker.main counts (a reused pid could be anything)
    $p = Get-CimInstance Win32_Process -Filter "ProcessId=$procId" -ErrorAction SilentlyContinue
    if ($p -and $p.CommandLine -like "*tracker.main*") { return $p }
    return $null
}

$pidFile = Join-Path $data "tracker.pid"
if (Test-Path $pidFile) {
    $old = [int](Get-Content $pidFile)
    if (Get-TrackerProcess $old) { "already running (pid $old)"; exit 0 }
    Remove-Item $pidFile
}
$stop = Join-Path $data "STOP"
if (Test-Path $stop) { Remove-Item $stop }          # a leftover STOP would make it exit right away
$out = Join-Path $data "tracker.out"
$err = Join-Path $data "tracker.err"
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
if (Test-Path $out) { Rename-Item $out "tracker.$stamp.out" }
if (Test-Path $err) { Rename-Item $err "tracker.$stamp.err" }
Start-Process python -ArgumentList '-u', '-m', 'tracker.main' -WorkingDirectory $root -WindowStyle Hidden `
    -RedirectStandardOutput $out -RedirectStandardError $err
Start-Sleep -Seconds 8
Get-Content $out -TotalCount 10
