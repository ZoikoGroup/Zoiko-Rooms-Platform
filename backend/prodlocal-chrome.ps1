# Opens ONE separate Chrome window that reaches the LOCAL production-mode copy of the app at https://app.zoikorooms.com.
# No administrator rights, no hosts-file change and nothing is installed on the PC:
#   * --host-resolver-rules sends app.zoikorooms.com to 127.0.0.1 for this window only (all your other windows still reach
#     the real site);
#   * --ignore-certificate-errors-spki-list makes this window trust ONLY the local proxy's own certificate key.
# The window uses a throwaway profile in %TEMP% (no saved logins; delete the folder when finished). Chrome shows a yellow
# "unsupported command-line flag" bar: that is expected.
#
# Run:   powershell -ExecutionPolicy Bypass -File .\prodlocal-chrome.ps1
# Needs the prodlocal stack running (docker compose -f docker-compose.yml -f docker-compose.prodlocal.yml --profile prodlocal up -d).

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$chrome = @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $chrome) { throw "Chrome was not found." }

$spki = (& python (Join-Path $here 'prodlocal-spki.py')).Trim()
if (-not $spki) { throw "Could not read the proxy's certificate. Is the prodlocal stack running?" }

$profile = Join-Path $env:TEMP 'zoiko-prodlocal-chrome'
Start-Process -FilePath $chrome -ArgumentList @(
    "--user-data-dir=`"$profile`"",
    "--no-first-run",
    "--host-resolver-rules=`"MAP app.zoikorooms.com 127.0.0.1`"",
    "--ignore-certificate-errors-spki-list=$spki",
    "https://app.zoikorooms.com/account/login"
)
Write-Host "Opened a separate Chrome window for the local production-mode app. Use it for the whole test, including the Google sign-in."
