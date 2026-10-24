# The owner's clean LAB TEST of the Solana runner tracker, started by Windows Task Scheduler at a time the owner chose
# -- so a Claude usage limit can't stop it (the Thu 22 Oct 6 AM test never ran because the Claude task that was to
# start it hit the weekly limit). The tracker never trades; tries that pass the bar go live on the TRACKER only, never
# to Discord customers.
# Runs `python tools\server_lab.py test-run --go --note <Note>`: copies the server's data, builds the dataset on this
# laptop, then learn + check A + check B run on the server; passing tries are chosen as live ideas (no restart).
# Meant for a one-time Task Scheduler entry -- this script does NOT register itself. Everything it prints is appended
# to data\lab_test_<yyyy-MM-dd>.log in this repo; a Claude task reads that log later and reports to the owner.
# Exit code (the tool's): 0 done, 1 failed or still running on the server (the log says how to finish it with
# `test-run --resume`), 2 stopped by a safety check, e.g. "not clean yet" (nothing changed).
param([Parameter(Mandatory = $true)][string]$Note)
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$data = Join-Path $root "data"
New-Item -ItemType Directory -Force $data | Out-Null
$log = Join-Path $data ("lab_test_{0}.log" -f (Get-Date -Format "yyyy-MM-dd"))

# The laptop's Python (Task Scheduler may not see the Microsoft Store "python" alias); plain "python" otherwise.
$py = Join-Path $env:LOCALAPPDATA "Python\pythoncore-3.14-64\python.exe"
if (-not (Test-Path $py)) { $py = "python" }
$env:PYTHONIOENCODING = "utf-8"
Set-Location $root
try {
    # the tool writes its own log lines (UTF-8, with a header and the exit code); the console copy is not needed
    & $py -u (Join-Path $root "tools\server_lab.py") --log $log test-run --go --note $Note | Out-Null
    $code = $LASTEXITCODE
} catch {
    $now = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Add-Content -Path $log -Value ("==== {0}  could not start Python ({1}): {2}" -f $now, $py, $_)
    $code = 1
}
exit $code
