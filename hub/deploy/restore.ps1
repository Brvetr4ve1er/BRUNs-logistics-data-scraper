# Rebuilds the hub's data from a backup drive and the paper with the two secrets, then
# proves that photos open. Guide: docs\hub\emergencies.md, "The PC is broken or gone".
#
# On a new PC:   .\restore.ps1            then run install.ps1
# As a drill:    .\restore.ps1 -Target C:\HubRestoreTest
param(
    [string]$Drive,
    [string]$Target,
    [string]$Snapshot = 'latest'
)
. "$PSScriptRoot\common.ps1"

Assert-Admin
$isDrill = [bool]$Target
if (-not $isDrill) { $Target = $Paths.Data }
$database = Join-Path $Target 'hub.sqlite3'
if ((Test-Path $database) -and (Test-Path (Join-Path $Target 'hub-key'))) {
    throw "$Target already holds a hub. Nothing was changed. For a drill, name an empty folder: -Target C:\HubRestoreTest"
}

Write-Step 'Folders and programs'
if ($isDrill) { Set-FolderAccess $Target } else { Initialize-Folders }
Install-Restic
Install-PythonEnvironment

if (-not (Test-Path $database)) {  # there already, if only the paper key failed last time
    $Drive = Find-BackupDrive $Drive
    if (-not (Test-Path (Join-Path (Get-RepositoryPath $Drive) 'config'))) { throw "$Drive holds no hub backup." }
    $hadPassword = Test-Path $BackupPasswordFile
    if (-not $hadPassword) {
        New-Item -ItemType Directory -Force $Paths.Secrets | Out-Null
        Save-Text $BackupPasswordFile (Read-Host '   Backup password, from the paper').Trim().ToUpperInvariant()
    }
    try {
        Write-Step 'Copying from the drive'
        Invoke-Restic $Drive @('restore', $Snapshot, '--tag', 'field-hub', '--target', $Target, '--verify')
    }
    catch {
        if (-not $hadPassword) { Remove-Item $BackupPasswordFile }  # probably mistyped
        throw
    }
    Move-Item (Join-Path $Target 'backup/restore-notes.json') $Target
    Move-Item (Join-Path $Target 'backup/hub.sqlite3') $database  # last: its presence means the copy is complete
    Remove-Item -Recurse (Join-Path $Target 'backup')
    if (-not $isDrill) { Initialize-Folders }  # the copied files take this PC's permissions
}

Write-Step 'Proving that it works'
$notes = Get-Content -Raw (Join-Path $Target 'restore-notes.json') | ConvertFrom-Json
Write-Host "   Backup of $($notes.host), made $($notes.made_at) with program version $($notes.code_version)"
Write-Host "   It needs the paper with hub key $($notes.key_id)"
Set-HubEnvironment $notes.host '0' $Target
Invoke-Manage migrate
Invoke-Manage restore_check --paper-key

if ($isDrill) {
    Write-Host "`nThe drill worked. The folder holds real data; delete it now:" -ForegroundColor Green
    Write-Host "   Remove-Item -Recurse -Force '$Target'"
}
else {
    Write-Host "`nThe data is back. Now run install.ps1 and give the same host name: $($notes.host)" -ForegroundColor Green
}
