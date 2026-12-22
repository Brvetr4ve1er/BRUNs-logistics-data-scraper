# Runs one manage.py command with the hub's settings, for example:
#   .\hub.ps1 check_hub
#   .\hub.ps1 verify_audit
#   .\hub.ps1 changepassword amina
. "$PSScriptRoot\common.ps1"
Assert-Admin
$config = Get-HubConfig
Set-HubEnvironment $config.Host $config.RetentionDays
Push-Location $HubFolder
try { & (Get-PythonPath) manage.py @args } finally { Pop-Location }
exit $LASTEXITCODE
