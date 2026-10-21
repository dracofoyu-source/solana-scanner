# Daily PRACTICE model for the Solana runner tracker -- learning only: it never trades, its picks are never a buy
# signal, and they are never shown to Discord customers.
# Runs `python tools\server_lab.py clean-up` (temp folders a day old) and then `practice-train --go`: copies the
# server's data, builds the dataset on this laptop, retrains the lab's own models on every counted coin so far, and
# makes that new version current on the server.
# Meant for Windows Task Scheduler -- this script does NOT register itself. Everything it prints is appended to
# data\practice_daily.log in this repo. Exit code: 0 done, 1 failed, 2 stopped by a safety check (nothing changed).
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$data = Join-Path $root "data"
New-Item -ItemType Directory -Force $data | Out-Null
$log = Join-Path $data "practice_daily.log"
if ((Test-Path $log) -and ((Get-Item $log).Length -gt 5MB)) { Move-Item -Force $log "$log.old" }

# The laptop's Python (Task Scheduler may not see the Microsoft Store "python" alias); plain "python" otherwise.
$py = Join-Path $env:LOCALAPPDATA "Python\pythoncore-3.14-64\python.exe"
if (-not (Test-Path $py)) { $py = "python" }
$env:PYTHONIOENCODING = "utf-8"
Set-Location $root
try {
    # the tool writes its own log lines (UTF-8, with a header and the exit code); the console copy is not needed
    # first: temp folders of earlier runs that are a day old and no longer running go (here and on the server);
    # if that fails the training still runs, and its exit code is the one this script returns
    & $py -u (Join-Path $root "tools\server_lab.py") --log $log clean-up | Out-Null
    & $py -u (Join-Path $root "tools\server_lab.py") --log $log practice-train --go | Out-Null
    $code = $LASTEXITCODE
} catch {
    $now = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Add-Content -Path $log -Value ("==== {0}  could not start Python ({1}): {2}" -f $now, $py, $_)
    $code = 1
}
exit $code
