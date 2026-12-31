<#
.SYNOPSIS
    Registers (or removes) a hidden Windows Task Scheduler task so
    ForeignAssetDesk starts automatically with NO CMD window.
.EXAMPLE
    .\Setup_AutoStart_Task.ps1            # Auto-start silently when you log in (no Admin required)
    .\Setup_AutoStart_Task.ps1 -AtStartup # Pre-login startup (run PowerShell as Administrator)
    .\Setup_AutoStart_Task.ps1 -Remove    # Uninstall the scheduled task
#>
param(
    [switch]$AtStartup,
    [switch]$Remove,
    [int]$Port = 8050
)

$TaskName = "ForeignAssetDesk Server"
$AppDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$VbsPath = Join-Path $AppDir "Start_App_Silent.vbs"

if ($Remove) {
    $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($existing) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Removed scheduled task: $TaskName" -ForegroundColor Green
    } else {
        Write-Host "Scheduled task not found: $TaskName" -ForegroundColor Yellow
    }
    exit 0
}

if (-not (Test-Path $VbsPath)) {
    throw "Missing launcher: $VbsPath"
}

$Action = New-ScheduledTaskAction `
    -Execute "wscript.exe" `
    -Argument "//nologo `"$VbsPath`" /nobrowser /port:$Port" `
    -WorkingDirectory $AppDir

if ($AtStartup) {
    $Trigger = New-ScheduledTaskTrigger -AtStartup
    $ModeText = "at Windows startup (pre-login)"
} else {
    $Trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
    $ModeText = "at user logon ($env:USERNAME)"
}

$Settings = New-ScheduledTaskSettingsSet `
    -Hidden `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -MultipleInstances IgnoreNew `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Runs ForeignAssetDesk silently in the background on TCP port $Port (logs in ForeignAssetDesk_Data\logs\server.log)." `
    -Force | Out-Null

Write-Host "Registered scheduled task '$TaskName' ($ModeText)." -ForegroundColor Green
Write-Host "To start it right now without waiting for reboot:" -ForegroundColor Cyan
Write-Host "  Start-ScheduledTask -TaskName '$TaskName'"
Write-Host "To check logs:" -ForegroundColor Cyan
Write-Host "  ..\ForeignAssetDesk_Data\logs\server.log"
Write-Host "To stop the server:" -ForegroundColor Cyan
Write-Host "  .\Stop_App.bat"
Write-Host "To uninstall auto-start:" -ForegroundColor Cyan
Write-Host "  .\Setup_AutoStart_Task.ps1 -Remove"
