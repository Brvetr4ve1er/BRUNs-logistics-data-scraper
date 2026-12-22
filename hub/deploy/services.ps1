# The four Windows services and the daily task. Used by install.ps1.
#
#   HubWeb      serve.py, on this PC only          always on
#   HubWorker   opens and reads photos             always on
#   HubCaddy    HTTPS for the network              always on
#   HubNightly  deletes what is due, then checks   started once a day by the task
#
# Each runs as its own Windows account, NT SERVICE\<name>. Such an account has no
# password, cannot sign in, and can open only the folders common.ps1 gives it.

function New-ServiceXml([string]$Name, [string]$Title, [string]$Description, [string]$Program,
                        [string]$Arguments, [hashtable]$Variables, [string]$Start = 'Automatic', [switch]$Restart) {
    $safe = { param($text) [Security.SecurityElement]::Escape($text) }
    $lines = @(
        '<service>'
        "  <id>$Name</id>"
        "  <name>$(& $safe $Title)</name>"
        "  <description>$(& $safe $Description)</description>"
        "  <executable>$(& $safe $Program)</executable>"
        "  <arguments>$(& $safe $Arguments)</arguments>"
        "  <workingdirectory>$(& $safe $HubFolder)</workingdirectory>"
        "  <startmode>$Start</startmode>"
        "  <serviceaccount><domain>NT SERVICE</domain><user>$Name</user></serviceaccount>"
        '  <requiredPrivileges><privilege>SeChangeNotifyPrivilege</privilege></requiredPrivileges>'
        "  <logpath>$(& $safe $Paths.Logs)</logpath>"
        '  <log mode="roll-by-size"><sizeThreshold>5120</sizeThreshold><keepFiles>4</keepFiles></log>'
        '  <stoptimeout>30 sec</stoptimeout>'
    )
    if ($Restart) {
        $lines += '  <onfailure action="restart" delay="5 sec"/>', '  <onfailure action="restart" delay="60 sec"/>'
        $lines += '  <resetfailure>1 hour</resetfailure>'
    }
    foreach ($key in $Variables.Keys | Sort-Object) {
        $lines += "  <env name=""$key"" value=""$(& $safe $Variables[$key])""/>"
    }
    ($lines + '</service>') -join "`r`n"
}

function Get-ServiceDefinitions([string]$HostName, [string]$RetentionDays) {
    $python = Get-PythonPath
    $hub = @{
        HUB_HOST = $HostName; HUB_DATA = $Paths.Data; HUB_RETENTION_DAYS = $RetentionDays
        PYTHONUTF8 = '1'; PYTHONUNBUFFERED = '1'
    }
    $caddyfile = Join-Path $PSScriptRoot 'Caddyfile'
    @{
        HubWeb = New-ServiceXml 'HubWeb' 'Field hub: web' 'The office pages and the address phones send photos to.' `
            $python 'serve.py' $hub -Restart
        HubWorker = New-ServiceXml 'HubWorker' 'Field hub: worker' 'Opens and reads the photos.' `
            $python 'manage.py worker' $hub -Restart
        HubCaddy = New-ServiceXml 'HubCaddy' 'Field hub: HTTPS' 'The only part the network can reach.' `
            (Join-Path $Paths.Tools 'caddy.exe') `
            "run --config ""$caddyfile"" --adapter caddyfile --envfile ""$DnsTokenFile""" `
            @{ HUB_HOST = $HostName; CADDY_STORAGE = Join-Path $Paths.Caddy 'storage' } -Restart
        HubNightly = New-ServiceXml 'HubNightly' 'Field hub: daily check' `
            'Runs for a moment each day: deletes what is due and checks the hub. Stopped is normal.' `
            "$env:SystemRoot\System32\cmd.exe" "/d /c ""$(Join-Path $PSScriptRoot 'nightly.cmd')""" $hub -Start 'Manual'
    }
}

function Install-HubServices([string]$HostName, [string]$RetentionDays) {
    $definitions = Get-ServiceDefinitions $HostName $RetentionDays
    foreach ($name in $definitions.Keys) {
        $program = Join-Path $Paths.Services "$name.exe"
        Copy-Item -Force (Join-Path $Paths.Tools 'winsw.exe') $program
        Save-Text (Join-Path $Paths.Services "$name.xml") $definitions[$name]
        if (Get-Service $name -ErrorAction SilentlyContinue) {
            Invoke-Checked "Removing the old $name service" $program @('uninstall')
        }
        Invoke-Checked "Installing the $name service" $program @('install')
        $account = (Get-CimInstance Win32_Service -Filter "Name='$name'").StartName
        if ($account -ne "NT SERVICE\$name") { throw "$name would run as '$account' instead of its own account." }
    }
}

function Install-DailyTask {
    # Noon, because the PC is off at night. A missed day is caught up when it is on again.
    $action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\sc.exe" -Argument 'start HubNightly'
    $trigger = New-ScheduledTaskTrigger -Daily -At '12:30'
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $account = New-ScheduledTaskPrincipal -UserId 'S-1-5-18' -LogonType ServiceAccount
    Register-ScheduledTask -Force -TaskName 'Field hub daily check' -Action $action -Trigger $trigger `
        -Settings $settings -Principal $account | Out-Null
}

function Invoke-NightlyCheck {
    # Proves that a service account, and not only an administrator, can open the database and the key.
    $file = Join-Path $Paths.Data 'last-check.json'
    if (Test-Path $file) { Remove-Item $file }
    Start-Service HubNightly
    (Get-Service HubNightly).WaitForStatus('Stopped', '00:05:00')
    if (-not (Test-Path $file)) {
        throw "The daily check did not finish. Look at $(Join-Path $Paths.Logs 'HubNightly.err.log')."
    }
    Get-Content -Raw $file | ConvertFrom-Json
}
