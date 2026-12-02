# Run ONCE in an ADMINISTRATOR PowerShell:  powershell -ExecutionPolicy Bypass -File .\prodlocal-admin-setup.ps1
#
# What it does (two changes to this PC, both reversible with prodlocal-admin-undo.ps1):
#   1. hosts file: points app.zoikorooms.com at THIS PC (127.0.0.1), so the browser reaches the local production-mode app.
#      While the line exists you cannot reach the real live site from this PC.
#   2. certificate: trusts Caddy's LOCAL root certificate for https. The certificate only signs the local app; anyone who can
#      read the Caddy data volume could issue certificates this PC trusts, so remove it with the undo script when you finish.
#
# Before running: the stack must be up so the certificate exists:
#   docker compose -f docker-compose.yml -f docker-compose.prodlocal.yml --profile prodlocal up -d

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$cert = Join-Path $here 'caddy-local-root.crt'

# 1. the certificate, straight from the running Caddy container
docker cp backend-caddy-1:/data/caddy/pki/authorities/local/root.crt $cert
if (-not (Test-Path $cert)) { throw "Could not copy Caddy's root certificate. Is the prodlocal stack running?" }

# 2. hosts entry (only if there is none yet)
$hosts = "$env:SystemRoot\System32\drivers\etc\hosts"
if (-not (Select-String -Path $hosts -Pattern 'app\.zoikorooms\.com' -Quiet)) {
    Add-Content -Path $hosts -Value "`r`n127.0.0.1 app.zoikorooms.com # zoiko prodlocal (remove this line to reach the real site again)"
    Write-Host "hosts: added 127.0.0.1 app.zoikorooms.com"
} else {
    Write-Host "hosts: an entry for app.zoikorooms.com already exists, left as it is"
}

# 3. trust the local root certificate
certutil -addstore -f Root $cert
Write-Host ""
Write-Host "Done. Close and reopen your browser, then open https://app.zoikorooms.com"
