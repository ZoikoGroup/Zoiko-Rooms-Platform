# Run in an ADMINISTRATOR PowerShell to undo prodlocal-admin-setup.ps1:  powershell -ExecutionPolicy Bypass -File .\prodlocal-admin-undo.ps1
# Removes the app.zoikorooms.com hosts line (so the real live site is reachable again) and the local Caddy root certificate.

$ErrorActionPreference = 'Stop'
$hosts = "$env:SystemRoot\System32\drivers\etc\hosts"
$kept = Get-Content $hosts | Where-Object { $_ -notmatch 'zoiko prodlocal' }
Set-Content -Path $hosts -Value $kept
Write-Host "hosts: the app.zoikorooms.com line was removed"

# Remove the trusted local root certificate (its name starts with "Caddy Local Authority").
$store = New-Object System.Security.Cryptography.X509Certificates.X509Store('Root', 'LocalMachine')
$store.Open('ReadWrite')
$found = $store.Certificates | Where-Object { $_.Subject -like '*Caddy Local Authority*' }
foreach ($c in $found) { $store.Remove($c); Write-Host "certificate removed: $($c.Subject)" }
$store.Close()
if (-not $found) { Write-Host "no Caddy local certificate was found in the trusted store" }
