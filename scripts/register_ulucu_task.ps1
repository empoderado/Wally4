param(
    [string]$AppPath = "C:\Apps\Wally4",
    [int]$IntervalMinutes = 30
)

$ErrorActionPreference = "Stop"
$AppPath = $AppPath.Trim('"').TrimEnd('\')
$PythonExe = Join-Path $AppPath ".venv\Scripts\python.exe"
$ScriptPath = Join-Path $AppPath "scripts\sync_ulucu_traffic.py"
$TaskName = "Sincronizar ULUCU Trafico"

if (-not (Test-Path $PythonExe)) {
    throw "No existe $PythonExe"
}
if (-not (Test-Path $ScriptPath)) {
    throw "No existe $ScriptPath"
}

$Action = New-ScheduledTaskAction `
    -Execute $PythonExe `
    -Argument "`"$ScriptPath`" --days-back 3" `
    -WorkingDirectory $AppPath

$Trigger = New-ScheduledTaskTrigger `
    -Once `
    -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes) `
    -RepetitionDuration (New-TimeSpan -Days 3650)

$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 10) `
    -MultipleInstances IgnoreNew

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Sincroniza automaticamente el trafico de personas ULUCU (ultimos 3 dias + hoy) hacia DrelerBD y SQLite local de Wally4." `
    -Force | Out-Null

Write-Host "[OK] Tarea programada '$TaskName' registrada cada $IntervalMinutes minutos."
