# The desktop button "Check the field hub": what is wrong, and the audit hash to write down.
. "$PSScriptRoot\common.ps1"
Assert-Admin
$config = Get-HubConfig
Set-HubEnvironment $config.Host $config.RetentionDays
try { Invoke-Manage check_hub } catch { Write-Attention 'Something needs attention: see the lines above.' }
Write-Host ''
Invoke-Manage verify_audit
