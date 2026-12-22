# Backs up the hub to a removable drive, checks the result, and records it.
#
# On the drive: a checked copy of the database, the sealed photos, and notes for the restore,
# all encrypted by restic. NOT on the drive: the hub key. The photos open only with that key,
# so whoever finds the drive and the backup password still sees no photo. The paper copy of
# the key is therefore needed for every restore. The database copy does hold names and
# numbers as text: the backup password is what protects those.
param([string]$Drive)
. "$PSScriptRoot\common.ps1"

function New-BackupPassword {
    # 25 characters from an alphabet of 32: 125 bits. No O/0 or I/1 mix-ups.
    $alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
    $random = New-Object byte[] 25
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($random)
    $letters = -join ($random | ForEach-Object { $alphabet[$_ -band 31] })
    ($letters -split '(.{5})' | Where-Object { $_ }) -join '-'
}

function Initialize-BackupDrive([string]$Drive) {
    $exists = Test-Path (Join-Path (Get-RepositoryPath $Drive) 'config')
    if ($exists -and -not (Test-Path $BackupPasswordFile)) {
        Save-Text $BackupPasswordFile (Read-Host '   This drive already holds backups. Type its backup password').Trim().ToUpperInvariant()
        try { Invoke-Restic $Drive @('cat', 'config') | Out-Null }
        catch { Remove-Item $BackupPasswordFile; throw 'That password does not open the drive.' }
    }
    if ($exists) { return }
    if ((Read-Host "   $Drive has no hub backup yet. Set it up? Files already on it stay. Type yes") -ne 'yes') { throw 'Stopped.' }
    if (-not (Test-Path $BackupPasswordFile)) {
        $password = New-BackupPassword
        Write-Host "`n   BACKUP PASSWORD:  $password`n" -ForegroundColor Yellow
        Write-Host '   Write it on the same paper as the hub key. Without it no backup can be opened.'
        while ((Read-Host '   Type it back from the paper').Trim() -ne $password) { Write-Attention 'Not the same. Look again.' }
        Save-Text $BackupPasswordFile $password
    }
    Invoke-Restic $Drive @('init')
}

function Compare-AuditLog([string]$File) {
    # An administrator could rewrite the audit log and all its hashes, but not the hash that an
    # unplugged drive has kept since the last backup.
    if (-not (Test-Path $File)) { return }
    $noted = ((Get-Content $File | Select-Object -Last 1) -split ' ')[-1]
    try { Invoke-Manage verify_audit --expect $noted }
    catch {
        Write-Attention 'The audit log no longer matches what this drive noted at the last backup.'
        Write-Attention 'If nobody restored an older backup, someone changed it: stop, and read emergencies.md.'
        if ((Read-Host '   Type yes only if you know the reason') -ne 'yes') { throw 'Stopped. Nothing was written to the drive.' }
    }
}

Assert-Admin
$config = Get-HubConfig
Set-HubEnvironment $config.Host $config.RetentionDays
$Drive = Find-BackupDrive $Drive
Initialize-BackupDrive $Drive

$copy = Join-Path $Paths.Data 'backup'
$proof = Join-Path $Paths.Data 'backup-proof'
$auditFile = Join-Path $Drive 'field-hub-audit.txt'
try {
    Write-Step 'Checking the audit log'
    Compare-AuditLog $auditFile

    Write-Step 'Copying the database'
    # First the database, then the photos: a photo is stored before the database mentions it,
    # so every photo in this copy is certain to be in the backup.
    Invoke-Manage backup_db $copy

    Write-Step "Encrypting to $Drive"
    Invoke-Restic $Drive @('unlock')  # clears only what an interrupted backup left behind
    Push-Location $Paths.Data
    try { Invoke-Restic $Drive @('backup', '--tag', 'field-hub', 'backup', 'captures') } finally { Pop-Location }
    $snapshot = (Invoke-Restic $Drive @('snapshots', '--tag', 'field-hub', '--latest', '1', '--json') | ConvertFrom-Json) |
        Sort-Object time | Select-Object -Last 1

    Write-Step 'Checking what is on the drive'
    Invoke-Restic $Drive @('check', '--read-data-subset=10%')
    Invoke-Restic $Drive @('restore', "$($snapshot.id):/backup", '--target', $proof)
    $here, $there = $copy, $proof | ForEach-Object { (Get-FileHash (Join-Path $_ 'hub.sqlite3')).Hash }
    if ($here -ne $there) { throw 'The database read back from the drive is not the one we saved. Use another drive.' }

    Write-Step 'Removing old backups'
    # Two months is also how long a deleted family stays on this drive.
    Invoke-Restic $Drive @('forget', '--tag', 'field-hub', '--group-by', 'tags', '--keep-within-daily', '7d',
        '--keep-within-weekly', '2m', '--prune')
    $notes = Get-Content -Raw (Join-Path $copy 'restore-notes.json') | ConvertFrom-Json
    if ($notes.audit_hash) { Add-Content $auditFile "$($notes.made_at) $($notes.audit_hash)" }
    Invoke-Manage backup_db --finished $snapshot.short_id
}
finally {
    foreach ($folder in $copy, $proof) { if (Test-Path $folder) { Remove-Item -Recurse -Force $folder } }
}
Write-Host "`nBackup finished and checked." -ForegroundColor Green
Write-Host "NOW UNPLUG $Drive (Safely Remove first) and lock it away. A plugged-in drive is lost together with the PC." -ForegroundColor Yellow
