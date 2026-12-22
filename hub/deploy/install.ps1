# Installs the field hub on this PC. Safe to run again: it repairs and updates settings,
# and never touches photos, the database contents or the key. Guide: docs\hub\install.md
#
#   powershell -ExecutionPolicy Bypass -File C:\FieldHub\app\hub\deploy\install.ps1
param(
    [string]$HostName,
    [string]$RetentionDays,
    [switch]$NewToken  # ask for the DNS token again
)
. "$PSScriptRoot\common.ps1"
. "$PSScriptRoot\services.ps1"

function Show-Pc {
    $edition = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion').EditionID
    $system = Get-CimInstance Win32_OperatingSystem
    Write-Host "   $($system.Caption), build $($system.BuildNumber)"
    if ([int]$system.BuildNumber -lt 22000) { throw 'This needs Windows 11.' }
    if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64') { throw 'This needs a PC with an Intel or AMD 64-bit processor.' }
    if ($edition -like 'Core*') {
        Write-Attention 'Windows Home cannot ask for a PIN at start-up (BitLocker). Upgrade to Pro before real documents.'
    }
    else { Write-Good "Edition $edition can use BitLocker with a PIN." }

    $free = [math]::Round((Get-PSDrive $env:SystemDrive.TrimEnd(':')).Free / 1GB)
    if ($free -lt 20) { throw "Only $free GB free on $env:SystemDrive. The hub needs at least 20 GB." }
    Write-Good "$free GB free."

    try { $tpm = Get-Tpm; $ready = $tpm.TpmPresent -and $tpm.TpmReady } catch { $ready = $false }
    if ($ready) { Write-Good 'The security chip (TPM) is ready.' }
    else { Write-Attention 'No working security chip (TPM) found. Turn it on in the BIOS; BitLocker needs it.' }

    # Reported only. This script never changes BitLocker.
    try {
        $volume = Get-BitLockerVolume -MountPoint $env:SystemDrive
        $kinds = @($volume.KeyProtector | ForEach-Object { "$($_.KeyProtectorType)" })
        $pin = ($kinds -like 'TpmPin*') -and ($kinds -notcontains 'Tpm')  # 'Tpm' alone starts without asking
        if ("$($volume.ProtectionStatus)" -eq 'On' -and $pin) { Write-Good 'BitLocker is on, with a PIN.' }
        elseif ("$($volume.ProtectionStatus)" -eq 'On') { Write-Attention 'BitLocker is on but WITHOUT a PIN. Add the PIN before real documents (install.md, step 2).' }
        else { Write-Attention 'BitLocker is OFF. Turn it on, with a PIN, before real documents (install.md, step 2).' }
    }
    catch { Write-Attention 'Windows did not tell whether BitLocker is on. Look at install.md, step 2.' }
}

function Assert-PortFree([int]$Port) {
    $used = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $used) { return }
    $name = (Get-Process -Id $used.OwningProcess -ErrorAction SilentlyContinue).ProcessName
    throw "The program '$name' already uses port $Port. Stop or remove it, then run this again."
}

function Read-HostName([string]$Known) {
    $name = if ($Known) { $Known } else { Read-Host '   Host name for the hub (for example hub.example.com)' }
    $name = $name.Trim().ToLowerInvariant()
    if ($name -notmatch '^([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$') { throw "'$name' is not a host name. No https:// and no slash." }
    $name
}

function Save-DnsToken {
    if ((Test-Path $DnsTokenFile) -and -not $NewToken) { Write-Good 'DNS token kept.'; return }
    $secret = Read-Host '   Cloudflare API token (it stays hidden)' -AsSecureString
    $token = (New-Object Net.NetworkCredential('', $secret)).Password.Trim()
    if ($token -notmatch '^[A-Za-z0-9_-]{35,300}$') { throw 'That does not look like a Cloudflare API token. Copy it again.' }
    # The folder already belongs to administrators and HubCaddy only.
    Save-Text $DnsTokenFile "DNS_TOKEN=$token`n"
    Write-Good 'DNS token saved. Only administrators and the HTTPS service can read it.'
}

function Initialize-Hub {
    $database = Join-Path $Paths.Data 'hub.sqlite3'
    $key = Join-Path $Paths.Data 'hub-key'
    if ((Test-Path $database) -and -not (Test-Path $key)) {
        # setup_hub would make a new key here, and the old photos would never open again.
        throw "There is a database but no hub key. Take the paper key and run: $PSScriptRoot\hub.ps1 restore_check --paper-key"
    }
    $isNew = -not (Test-Path $key)
    Invoke-Manage setup_hub
    Invoke-Manage collectstatic --noinput
    if (-not $isNew) { return }
    Write-Host "`n   Write the key above on paper now, clearly, twice. Then type it back FROM THE PAPER." -ForegroundColor Yellow
    while ($true) {
        try { Invoke-Manage restore_check --paper-key; break }
        catch { Write-Attention 'The paper and the key are not the same. Correct the paper and type it again.' }
    }
    Read-Host '   Press Enter to clear the key from the screen'
    Clear-Host
}

function Set-Firewall {
    Get-NetFirewallRule -Group 'Field hub' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -Group 'Field hub' -DisplayName 'Field hub: HTTPS from the office network' -Direction Inbound `
        -Action Allow -Protocol TCP -LocalPort 443 -Program (Join-Path $Paths.Tools 'caddy.exe') `
        -Profile Private -RemoteAddress LocalSubnet | Out-Null
    Write-Good 'Port 443 is open to the office network only. Port 80 stays closed.'
    $private = Get-NetFirewallProfile -Name Private
    if ("$($private.Enabled)" -ne 'True' -or "$($private.DefaultInboundAction)" -eq 'Allow') {
        Write-Attention 'Windows Firewall is off or lets everything in on private networks. Turn it on.'
    }
    foreach ($network in Get-NetConnectionProfile | Where-Object { "$($_.NetworkCategory)" -eq 'Public' }) {
        Write-Attention "Windows treats '$($network.Name)' as public, so phones are blocked. If this is the office network: Settings > Network > its properties > Private."
    }
}

function New-DesktopButton([string]$Title, [string]$Script) {
    $file = Join-Path $env:PUBLIC "Desktop\$Title.cmd"
    Save-Text $file ("@echo off`r`npowershell.exe -NoProfile -Command ""Start-Process powershell.exe -Verb RunAs -ArgumentList " +
        "'-NoProfile -NoExit -ExecutionPolicy Bypass -File $(Join-Path $PSScriptRoot $Script)'""`r`n")
}

# ---- The installation -------------------------------------------------------------

Assert-Admin
if ($HubFolder -ne (Join-Path $Paths.App 'hub')) {
    throw "Put the program in $($Paths.App) first (install.md, step 5). The services cannot read $HubFolder."
}

Write-Step '1 of 8  This PC'
Show-Pc

Write-Step '2 of 8  Settings'
$old = if (Test-Path $Paths.Config) { Get-HubConfig } else { $null }
$HostName = Read-HostName $(if ($HostName) { $HostName } elseif ($old) { $old.Host })
if (-not $RetentionDays) {
    $RetentionDays = if ($old) { $old.RetentionDays } else {
        (Read-Host '   Delete closed families after how many days? Use the number in your ANPDP declaration; 0 = never').Trim()
    }
}
if ($RetentionDays -notmatch '^\d{1,5}$') { throw 'The number of days must be a whole number.' }
if ($old -and $old.Host -ne $HostName) {
    Write-Attention "The name changes from $($old.Host) to $HostName. Every phone must be set up again."
}
Write-Good "$HostName, deletion after $RetentionDays days"

Write-Step '3 of 8  Folders and permissions'
Stop-HubServices
Assert-PortFree 443
Assert-PortFree 8000
Initialize-Folders
Save-Text $Paths.Config (@{ Host = $HostName; RetentionDays = $RetentionDays } | ConvertTo-Json)
Save-DnsToken
Write-Good "Data is in $($Paths.Data)"

Write-Step '4 of 8  Programs (several minutes the first time)'
Install-PythonEnvironment
Write-Good "Python $PythonVersion and its packages"
Install-Restic
Install-Winsw
Write-Good 'restic (backup) and WinSW (services)'
Install-Caddy
Write-Good 'Caddy (HTTPS)'

Write-Step '5 of 8  Database, key and first administrator'
Set-HubEnvironment $HostName $RetentionDays
Initialize-Hub
if ($old -and $old.RetentionDays -ne $RetentionDays -and [int]$RetentionDays) {
    Write-Attention "The daily check deletes for good. With $RetentionDays days it would delete now:"
    Invoke-Manage purge --dry-run
    if ((Read-Host '   Type yes to go on') -ne 'yes') { throw 'Stopped. Run this again with the right number of days.' }
}

Write-Step '6 of 8  Services'
Test-Caddyfile
Install-HubServices $HostName $RetentionDays
Install-DailyTask
Set-Firewall
Start-HubServices

Write-Step '7 of 8  Checking (a new certificate takes a minute or two)'
Wait-ForHub @('web') 60
$daily = Invoke-NightlyCheck
if ($daily.problems -match 'hub key') { throw "The services cannot open the hub key: $($daily.problems -match 'hub key')" }
Write-Good 'The services can open the database and the key.'
try {
    Wait-ForHub @('website') 240
    Write-Good "https://$HostName has a valid certificate."
}
catch { Write-Attention "No valid certificate yet. Read the lines above and $(Join-Path $Paths.Logs 'HubCaddy.err.log'), then run this again." }

Write-Step '8 of 8  Desktop buttons'
New-DesktopButton 'Back up the field hub' 'backup.ps1'
New-DesktopButton 'Check the field hub' 'check.ps1'
Write-Good '"Back up the field hub" and "Check the field hub" are on the desktop.'

Write-Host "`nInstalled. Next: make the first backup, then read docs\hub\before-real-documents.md." -ForegroundColor Green
Write-Host "Office address: https://$HostName"
