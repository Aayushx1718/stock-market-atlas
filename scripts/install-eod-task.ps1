[CmdletBinding()]
param(
    [ValidateSet('EOD', 'Daily News')]
    [string]$Job = 'EOD'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$name = "Stock Market Atlas $Job"
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$script = if ($Job -eq 'EOD') { 'run-eod.cmd' } else { 'run-news.cmd' }
$runner = Join-Path $PSScriptRoot $script
if (-not (Test-Path -LiteralPath $runner -PathType Leaf)) { throw "Missing runner: $runner" }
$action = New-ScheduledTaskAction -Execute $env:ComSpec -Argument ('/d /c ""{0}""' -f $runner) -WorkingDirectory $root
$interval = 30
$start = (Get-Date).AddMinutes(1)
if ($Job -eq 'Daily News') {
    # Quarter-hour checks cover the exchange session and provider retries.
    $interval = 15
    $utc = [DateTime]::UtcNow
    $start = $utc.Date.AddMinutes(([math]::Floor($utc.TimeOfDay.TotalMinutes / 15) + 1) * 15).ToLocalTime()
}
$repeat = New-ScheduledTaskTrigger -Once -At $start -RepetitionInterval (New-TimeSpan -Minutes $interval)
$logon = New-ScheduledTaskTrigger -AtLogOn -User $user
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 10) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive
Register-ScheduledTask -TaskName $name -Action $action -Trigger @($repeat, $logon) -Settings $settings -Principal $principal -Force
Write-Host 'Registered for the current Windows user. The Atlas server and browser may be closed.'
Write-Host 'For runs while signed out, open task Properties and set Run whether user is logged on or not.'
