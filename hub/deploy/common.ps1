# Shared by install, backup, restore, update and hub. Runs in Windows PowerShell 5.1.
Set-StrictMode -Version 3
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'  # its progress bar makes 5.1 downloads crawl

$HubFolder = Split-Path $PSScriptRoot
$Root = if ($env:HUB_ROOT) { $env:HUB_ROOT } else { "$env:SystemDrive\FieldHub" }
$Paths = @{
    App      = Join-Path $Root 'app'
    Data     = Join-Path $Root 'data'
    Tools    = Join-Path $Root 'tools'
    Services = Join-Path $Root 'services'
    Caddy    = Join-Path $Root 'caddy'
    Secrets  = Join-Path $Root 'secrets'
    Logs     = Join-Path $Root 'logs'
    Config   = Join-Path $Root 'hub.json'
}
$DnsTokenFile = Join-Path $Paths.Caddy 'dns-token.env'
$BackupPasswordFile = Join-Path $Paths.Secrets 'backup-password.txt'
$RunningServices = 'HubWeb', 'HubWorker', 'HubCaddy'

# ---- Pinned downloads --------------------------------------------------------
# To move to a newer version, change version, address and hash together.

# https://pypi.org/project/uv/0.14.0/#files (made by Astral; the hash is on that page)
$UvUrl = 'https://files.pythonhosted.org/packages/bf/58/06a44d31faa6c149eb8ff52b5f8788a1a7ab49a99600d648c49c96d0f53d/uv-0.14.0-py3-none-win_amd64.whl'
$UvSha256 = 'bf2aa77b0798ddc74520593c4a89f37deca603761eec08a792587a934f42ecb3'

# uv checks the hash of this Python itself. Do not use the python.org installer:
# its SQLite can corrupt the database (settings.py refuses to start with it).
$PythonVersion = '3.14.11'

# Microsoft's C++ runtime. The packages that read photos (onnxruntime, pyclipper) need its
# msvcp140.dll, which a new Windows does not have. Fixed address and hash from Microsoft's catalogue:
# https://github.com/microsoft/winget-pkgs/tree/master/manifests/m/Microsoft/VCRedist/2015%2B/x64/14.52.37029.0
$RuntimeVersion = '14.52'
$RuntimeUrl = 'https://download.visualstudio.microsoft.com/download/pr/78d061c5-9ef3-42ab-98ed-3309d1095dc4/9C02C9ED120F671B900E6B9471D890E3B2414117A7E53F4AE2E855466FA2B7C9/VC_redist.x64.exe'
$RuntimeSha256 = '9c02c9ed120f671b900e6b9471d890e3b2414117a7e53f4ae2e855466fa2b7c9'

# https://www.nuget.org/packages/WinSW/2.15.0. The .NET Framework build is used because
# Windows Update keeps that framework patched; the other build carries its own copy of .NET 8.
$WinswUrl = 'https://api.nuget.org/v3-flatcontainer/winsw/2.15.0/winsw.2.15.0.nupkg'
$WinswSha256 = '1c20b9f4495a6163c76a658753fae347085f4cfed09a43861db2e968e64ce31f'

# https://github.com/restic/restic/releases/tag/v0.20.0 (hash as in its SHA256SUMS)
$ResticUrl = 'https://github.com/restic/restic/releases/download/v0.20.0/restic_0.20.0_windows_amd64.zip'
$ResticSha256 = 'bba9061c3dce081701ab353ec8cb73a78be73b71a538aad560f2d1067602b7fe'

# Caddy with a DNS plugin has no official release and so no official hash: caddyserver.com
# compiles one on request, and the result can change from day to day. So we compile it here.
# deploy\caddy\go.sum holds the hash of every source file, and Go builds the same program,
# bit for bit, on any PC. $CaddySha256 is what this exact build gave on another machine; a
# difference is worth reporting, but the sources and the compiler were checked all the same.
# https://go.dev/dl/ (hash on that page)
$GoUrl = 'https://dl.google.com/go/go1.27.5.windows-amd64.zip'
$GoSha256 = 'd32fac0b088b92c35df5c230fd5e8a71f3b68c5196c5c53dd349cbcb989e1847'
$CaddySha256 = 'db00fa55567862bbebfa40fb522dce8e473888a3c70b5314f34c52f477802acb'

# ---- Messages ----------------------------------------------------------------

function Write-Step([string]$Text) { Write-Host "`n== $Text" -ForegroundColor Cyan }
function Write-Good([string]$Text) { Write-Host "   OK   $Text" -ForegroundColor Green }
function Write-Attention([string]$Text) { Write-Host "   LOOK $Text" -ForegroundColor Yellow }

function Assert-Admin {
    $me = New-Object Security.Principal.WindowsPrincipal ([Security.Principal.WindowsIdentity]::GetCurrent())
    if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'Run this as administrator: right-click PowerShell, "Run as administrator", then try again.'
    }
}

function Invoke-Checked([string]$What, [string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit code $LASTEXITCODE). The reason is printed above." }
}

# ---- Settings and manage.py ----------------------------------------------------

function Save-Text([string]$Path, [string]$Text) {
    [IO.File]::WriteAllText($Path, $Text)  # UTF-8 without the mark that Set-Content adds in 5.1
}

function Get-HubConfig {
    if (-not (Test-Path $Paths.Config)) { throw "The hub is not installed here ($($Paths.Config) is missing). Run install.ps1 first." }
    Get-Content -Raw $Paths.Config | ConvertFrom-Json
}

function Get-PythonPath {
    $windows = Join-Path $HubFolder '.venv\Scripts\python.exe'
    if (Test-Path $windows) { $windows } else { Join-Path $HubFolder '.venv/bin/python' }
}

function Set-HubEnvironment([string]$HostName, [string]$RetentionDays, [string]$DataFolder = $Paths.Data) {
    $env:HUB_HOST = $HostName
    $env:HUB_DATA = $DataFolder
    $env:HUB_RETENTION_DAYS = $RetentionDays
    $env:HUB_DEV = ''
    $env:PYTHONUTF8 = '1'
}

function Invoke-Manage {
    Push-Location $HubFolder
    try { Invoke-Checked "manage.py $($args[0])" (Get-PythonPath) (@('manage.py') + $args) }
    finally { Pop-Location }
}

# ---- Folders and permissions ---------------------------------------------------

function Get-ServiceSid([string]$Service) {
    # Windows derives the account NT SERVICE\<name> from the name, on every PC the same.
    $sha1 = [Security.Cryptography.SHA1]::Create()
    $hash = $sha1.ComputeHash([Text.Encoding]::Unicode.GetBytes($Service.ToUpperInvariant()))
    'S-1-5-80-' + ((0..4 | ForEach-Object { [BitConverter]::ToUInt32($hash, 4 * $_) }) -join '-')
}

function Get-FolderSddl([string[]]$Modify, [string[]]$Read) {
    # Full control for Windows itself (SY) and administrators (BA); nothing inherited (P).
    $rules = @('(A;OICI;FA;;;SY)', '(A;OICI;FA;;;BA)')
    $rules += $Modify | Where-Object { $_ } | ForEach-Object { "(A;OICI;0x1301bf;;;$_)" }
    $rules += $Read | Where-Object { $_ } | ForEach-Object { "(A;OICI;0x1200a9;;;$_)" }
    'D:P' + ($rules -join '')
}

function Set-FolderAccess([string]$Path, [string[]]$Modify = @(), [string[]]$Read = @()) {
    New-Item -ItemType Directory -Force $Path | Out-Null
    $access = [Security.AccessControl.AccessControlSections]::Access
    $acl = Get-Acl $Path
    $acl.SetSecurityDescriptorSddlForm((Get-FolderSddl $Modify $Read), $access)
    Set-Acl -Path $Path -AclObject $acl

    $wanted = @('S-1-5-18', 'S-1-5-32-544') + $Modify + $Read | Sort-Object -Unique
    $found = (Get-Acl $Path).GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) |
        ForEach-Object { $_.IdentityReference.Value } | Sort-Object -Unique
    if (Compare-Object $wanted $found) { throw "Windows did not accept the permissions for $Path." }
}

function Initialize-Folders {
    $users = 'S-1-5-32-545', 'S-1-5-80-0'  # Users; all services
    $web, $worker, $nightly, $caddy = 'HubWeb', 'HubWorker', 'HubNightly', 'HubCaddy' | ForEach-Object { Get-ServiceSid $_ }
    # Programs: everyone may read, only administrators may change.
    Set-FolderAccess $Root -Read $users
    foreach ($folder in $Paths.Tools, $Paths.Services) { New-Item -ItemType Directory -Force $folder | Out-Null }
    Set-FolderAccess $Paths.Secrets
    Set-FolderAccess $Paths.Caddy -Modify $caddy
    Set-FolderAccess $Paths.Logs -Modify $web, $worker, $nightly, $caddy
    Set-FolderAccess $Paths.Data -Modify $web, $worker, $nightly
    # Everything inside takes the permissions of the data folder, whoever created it.
    Invoke-Checked 'Setting permissions on the data folder' 'icacls.exe' @((Join-Path $Paths.Data '*'), '/reset', '/T', '/C', '/Q')
}

# ---- Tools -----------------------------------------------------------------------

function Test-Hash([string]$Path, [string]$Sha256) {
    (Test-Path $Path) -and (Get-FileHash -Algorithm SHA256 $Path).Hash -eq $Sha256
}

function Get-Download([string]$Url, [string]$Sha256, [string]$Path) {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $Path
    if (-not (Test-Hash $Path $Sha256)) {
        Remove-Item $Path
        throw "The file from $Url is not the one we expected, so it was deleted. Try again later; if it happens twice, do not continue."
    }
}

function Expand-OneFile([string]$Archive, [string]$Name, [string]$Destination) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [IO.Compression.ZipFile]::OpenRead($Archive)
    try {
        $entry = $zip.Entries | Where-Object { $_.FullName -eq $Name }
        if (-not $entry) { throw "$Name is not inside $Archive." }
        [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $Destination, $true)
    }
    finally { $zip.Dispose() }
}

function Install-FromZip([string]$Name, [string]$Url, [string]$Sha256, [string]$Entry) {
    # The hash is in the name of the marker, so a new pin downloads again.
    $program = Join-Path $Paths.Tools $Name
    $marker = "$program.$($Sha256.Substring(0, 12)).ok"
    if ((Test-Path $program) -and (Test-Path $marker)) { return }
    $archive = Join-Path $Paths.Tools 'download.tmp'
    Get-Download $Url $Sha256 $archive
    Expand-OneFile $archive $Entry $program
    Remove-Item $archive
    Get-ChildItem $Paths.Tools -Filter "$Name.*.ok" | Remove-Item
    New-Item -ItemType File $marker | Out-Null
}

function Install-Restic { Install-FromZip 'restic.exe' $ResticUrl $ResticSha256 'restic_0.20.0_windows_amd64.exe' }
function Install-Winsw { Install-FromZip 'winsw.exe' $WinswUrl $WinswSha256 'lib/net462-full/WinSW.NET462.exe' }

function Install-CppRuntime {
    $file = "$env:SystemRoot\System32\msvcp140.dll"
    if (Test-Path $file) {
        $found = [Diagnostics.FileVersionInfo]::GetVersionInfo($file)
        if ([version]"$($found.FileMajorPart).$($found.FileMinorPart)" -ge [version]$RuntimeVersion) { return }
    }
    $setup = Join-Path $Paths.Tools 'vc_redist.exe'
    Get-Download $RuntimeUrl $RuntimeSha256 $setup
    $done = Start-Process -FilePath $setup -ArgumentList '/install', '/quiet', '/norestart' -Wait -PassThru
    Remove-Item $setup
    # 3010: installed, wants a restart. 1638: a newer one is already there.
    if ($done.ExitCode -notin 0, 3010, 1638) { throw "Microsoft's C++ runtime was not installed (exit code $($done.ExitCode))." }
}

function Install-PythonEnvironment {
    Install-CppRuntime
    Install-FromZip 'uv.exe' $UvUrl $UvSha256 'uv-0.14.0.data/scripts/uv.exe'
    # Everything inside our folder: the services cannot read an administrator's profile.
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $Paths.Tools 'python'
    $env:UV_CACHE_DIR = Join-Path $Paths.Tools 'uv-cache'
    $env:UV_PYTHON_PREFERENCE = 'only-managed'
    $env:UV_PYTHON_INSTALL_BIN = '0'
    $env:UV_PYTHON_INSTALL_REGISTRY = '0'
    $env:UV_PYTHON = $PythonVersion
    $env:UV_LINK_MODE = 'copy'  # a hard link would keep the permissions of the cache
    Push-Location $HubFolder
    try {
        Invoke-Checked 'Installing Python packages' (Join-Path $Paths.Tools 'uv.exe') @('sync', '--frozen', '--no-dev', '--compile-bytecode')
    }
    finally { Pop-Location }
    # Without this, a missing Windows file would only show later, as photos that are never read.
    Invoke-Checked 'Loading the programs that open and read photos (restart the PC and try again)' (Get-PythonPath) @(
        '-c', 'import cryptography, cv2, fastmrz, onnxruntime, PIL, pyclipper, pyrage, rapidocr')
}

function Install-Caddy {
    $program = Join-Path $Paths.Tools 'caddy.exe'
    if (Test-Hash $program $CaddySha256) { return }
    $build = Join-Path $Paths.Tools 'caddy-build'
    if (Test-Path $build) { Remove-Item -Recurse -Force $build }
    New-Item -ItemType Directory $build | Out-Null
    $archive = Join-Path $build 'go.zip'
    Get-Download $GoUrl $GoSha256 $archive
    Invoke-Checked 'Unpacking Go' "$env:SystemRoot\System32\tar.exe" @('-xf', $archive, '-C', $build)
    Copy-Item -Recurse (Join-Path $PSScriptRoot 'caddy') (Join-Path $build 'source')
    $settings = @{
        GOROOT = ''; GOFLAGS = '-modcacherw'; GOENV = 'off'; GOTOOLCHAIN = 'local'; GOPROXY = 'https://proxy.golang.org'
        GOPATH = Join-Path $build 'path'; GOCACHE = Join-Path $build 'cache'
        CGO_ENABLED = '0'; GOOS = 'windows'; GOARCH = 'amd64'; GOAMD64 = 'v1'
    }
    foreach ($name in $settings.Keys) { Set-Item "env:$name" $settings[$name] }
    Push-Location (Join-Path $build 'source')
    try {
        # -buildid= and -trimpath keep line endings and folder names out of the result.
        Invoke-Checked 'Building Caddy' (Join-Path $build 'go\bin\go.exe') @(
            'build', '-mod=readonly', '-trimpath', '-buildvcs=false', '-ldflags=-s -w -buildid=', '-o', (Join-Path $build 'caddy.exe'), '.')
    }
    finally { Pop-Location }
    $made = Join-Path $build 'caddy.exe'
    if (-not (Test-Hash $made $CaddySha256)) {
        Write-Attention "Caddy was built from checked sources, but differs from the build we compared with."
        Write-Attention "Please report both numbers: expected $CaddySha256, got $((Get-FileHash $made).Hash)."
    }
    Move-Item -Force $made $program
    Remove-Item -Recurse -Force $build
}

function Test-Caddyfile {
    $env:CADDY_STORAGE = Join-Path $Paths.Caddy 'storage'
    Invoke-Checked 'Checking the Caddy settings' (Join-Path $Paths.Tools 'caddy.exe') @(
        'validate', '--config', (Join-Path $PSScriptRoot 'Caddyfile'), '--adapter', 'caddyfile', '--envfile', $DnsTokenFile)
}

# ---- Services ---------------------------------------------------------------------

function Stop-HubServices {
    foreach ($name in 'HubCaddy', 'HubWorker', 'HubWeb', 'HubNightly') {
        if (Get-Service $name -ErrorAction SilentlyContinue) { Stop-Service $name -Force }
    }
}

function Start-HubServices([string[]]$Names = $RunningServices) { $Names | ForEach-Object { Start-Service $_ } }

function Wait-ForHub([string[]]$Checks, [int]$Seconds) {
    # Quietly at first: starting takes a moment, and a new certificate a minute or two.
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        try { Invoke-Manage check_hub --only @Checks | Out-Null; return }
        catch { Start-Sleep -Seconds 5 }
    }
    Invoke-Manage check_hub --only @Checks
}

# ---- Backup drive --------------------------------------------------------------------

function Get-OtherDrives {
    [IO.DriveInfo]::GetDrives() | Where-Object {
        $_.IsReady -and $_.DriveType -in 'Removable', 'Fixed' -and $_.Name.TrimEnd('\') -ne $env:SystemDrive
    } | ForEach-Object { $_.Name.TrimEnd('\') }
}

function Get-RepositoryPath([string]$Drive) { Join-Path $Drive 'field-hub-backup' }

function Find-BackupDrive([string]$Drive) {
    if ($Drive) { return $Drive }
    $found = @(Get-OtherDrives | Where-Object { Test-Path (Join-Path (Get-RepositoryPath $_) 'config') })
    if ($found.Count -eq 1) { return $found[0] }
    if ($found.Count -gt 1) { throw "Several backup drives are plugged in: $($found -join ', '). Keep only one in." }
    $others = @(Get-OtherDrives)
    if (-not $others) { throw 'No backup drive found. Plug it in and try again.' }
    Write-Host "   Drives plugged in: $($others -join ', ')"
    $answer = (Read-Host '   Which one is the backup drive? (for example E:)').Trim().TrimEnd('\')
    if ($answer -notin $others) { throw "$answer is not one of those drives." }
    $answer
}

function Invoke-Restic([string]$Drive, [string[]]$Arguments) {
    $program = Join-Path $Paths.Tools 'restic.exe'
    & $program --repo (Get-RepositoryPath $Drive) --password-file $BackupPasswordFile --no-cache @Arguments
    if ($LASTEXITCODE -ne 0) { throw "restic $($Arguments[0]) failed (exit code $LASTEXITCODE). The reason is printed above." }
}
