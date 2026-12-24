# Register a separate intraday task only. Preserve existing EOD and news registrations.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$data = if ($env:ATLAS_DATA_DIR) { $env:ATLAS_DATA_DIR } else { Join-Path $root 'data' }
$data = (Resolve-Path -LiteralPath $data).ProviderPath
if ($data.Contains('%') -or $root.Contains('%')) { throw 'Use a path without percent signs.' }
if (!(Test-Path -LiteralPath (Join-Path $data 'real.sqlite3') -PathType Leaf)) { throw "Check ATLAS_DATA_DIR: $data" }
$name = 'Stock Market Atlas Intraday'
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
    Write-Host 'Existing task preserved. Check its action, account and data directory.'
    Get-ScheduledTask -TaskName $name | Select-Object -ExpandProperty Actions
    return
}
$config = Get-Content -Raw -LiteralPath (Join-Path $data 'live-bars.json') | ConvertFrom-Json
if ($config.provider -ne 'kite' -or $config.authorized -ne $true -or !$config.listings) { throw 'Check live-bars.json.' }
if (!$env:ATLAS_KITE_API_KEY -or !$env:ATLAS_KITE_ACCESS_TOKEN) { throw 'Configure credentials for the Windows task account.' }
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$runner = Join-Path $PSScriptRoot 'run-live-bars.cmd'
$action = New-ScheduledTaskAction -Execute $env:ComSpec -Argument ('/d /v:off /c ""{0}" "{1}""' -f $runner, $data) -WorkingDirectory $root
$repeat = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) -RepetitionInterval (New-TimeSpan -Minutes 1)
$logon = New-ScheduledTaskTrigger -AtLogOn -User $user
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive
Register-ScheduledTask -TaskName $name -Action $action -Trigger @($repeat, $logon) -Settings $settings -Principal $principal
