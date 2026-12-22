# Moves the hub to a named version, and back again by itself if the new version does not work.
#   .\update.ps1 -Tag v1.2.0
param(
    [Parameter(Mandatory)][string]$Tag,
    [switch]$SkipDriveBackup  # only if you made a backup today
)
. "$PSScriptRoot\common.ps1"

function Invoke-Git { & git -C $HubFolder @args; if ($LASTEXITCODE -ne 0) { throw "git $($args[0]) failed. The reason is printed above." } }

$environment = Join-Path $HubFolder '.venv'
$oldEnvironment = Join-Path $HubFolder '.venv-before-update'
$database = Join-Path $Paths.Data 'hub.sqlite3'
$copy = Join-Path $Paths.Data 'before-update'

function Undo-Update([string]$Commit) {
    Stop-HubServices
    Invoke-Git checkout --quiet --detach $Commit
    if (Test-Path $oldEnvironment) {
        if (Test-Path $environment) { Remove-Item -Recurse -Force $environment }
        Move-Item $oldEnvironment $environment
    }
    # The -wal and -shm files belong to the newer database and would spoil the old one.
    foreach ($ending in '', '-wal', '-shm') { if (Test-Path "$database$ending") { Remove-Item -Force "$database$ending" } }
    Copy-Item (Join-Path $copy 'hub.sqlite3') $database
    Invoke-Manage collectstatic --noinput
    Start-HubServices
}

Assert-Admin
$config = Get-HubConfig
Set-HubEnvironment $config.Host $config.RetentionDays

Write-Step "Finding $Tag"
if (Invoke-Git status --porcelain --untracked-files=no) { throw 'Program files were changed on this PC. Undo those changes first (git status shows them).' }
$old = Invoke-Git rev-parse HEAD
Invoke-Git fetch --quiet --tags origin
$new = Invoke-Git rev-parse --verify --quiet "refs/tags/$Tag^{commit}"
if ($new -eq $old) { Write-Good "Already on $Tag."; return }
Write-Host "   From $old`n   to   $new ($Tag)"
Invoke-Git log --oneline --no-decorate -20 "$old..$new"
if ((Read-Host '   Is this the version you were told to install? Type yes') -ne 'yes') { throw 'Stopped. Nothing was changed.' }

if (-not $SkipDriveBackup) { & "$PSScriptRoot\backup.ps1" }

Write-Step 'Updating (phones keep their photos meanwhile)'
Stop-HubServices
$copied = $false
try {
    Invoke-Manage backup_db $copy
    $copied = $true
    if (Test-Path $oldEnvironment) { Remove-Item -Recurse -Force $oldEnvironment }
    Move-Item $environment $oldEnvironment
    Invoke-Git checkout --quiet --detach $new
    Install-PythonEnvironment
    Invoke-Manage migrate
    Invoke-Manage collectstatic --noinput
    Test-Caddyfile
    Write-Step 'Checking the new version'
    # Caddy stays closed until this passes. A photo accepted now would be lost by going back.
    Start-HubServices 'HubWeb', 'HubWorker'
    Wait-ForHub @('database', 'key', 'audit', 'worker', 'web') 60
}
catch {
    $reason = $_
    Write-Attention "The update did not work: $reason"
    if (-not $copied) { Start-HubServices; throw 'Nothing was changed. The hub runs as before.' }
    Write-Step 'Going back'
    Undo-Update $old
    Wait-ForHub @('database', 'key', 'web') 60
    Remove-Item -Recurse -Force $copy
    throw "The old version and its data are back and running. Send this text to whoever made ${Tag}: $reason"
}
Start-HubServices 'HubCaddy'
Remove-Item -Recurse -Force $copy, $oldEnvironment
Write-Host "`nThe hub now runs $Tag." -ForegroundColor Green
try { Wait-ForHub @('website') 120 }
catch { Write-Attention 'Phones cannot connect yet: see the lines above.' }
Write-Host 'If the release notes ask for it, run install.ps1 again (new Caddy, services or settings).'
