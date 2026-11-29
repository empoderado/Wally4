param(
    [string]$AppPath = ""
)

$ErrorActionPreference = "Stop"
$scriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
if ([string]::IsNullOrWhiteSpace($AppPath)) {
    $AppPath = Resolve-Path (Join-Path $scriptRoot "..")
}
$AppPath = ([string]$AppPath).Trim('"').TrimEnd('\')
$script:WallyAgentAppPath = $AppPath
. (Join-Path $AppPath "scripts\service_helpers.ps1")
Set-Location $AppPath

function Get-EnvValue {
    param(
        [string]$Key,
        [string]$Default = ""
    )
    $envPath = Join-Path $AppPath ".env"
    if (-not (Test-Path $envPath)) {
        return $Default
    }
    $line = Get-Content $envPath | Where-Object { $_ -match "^\s*$Key\s*=" } | Select-Object -First 1
    if (-not $line) {
        return $Default
    }
    return (($line -split "=", 2)[1]).Trim()
}

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
}

Ensure-WallyAgentVenv -AppPath $AppPath

$logsDir = Join-Path $AppPath "logs"
if (-not (Test-Path $logsDir)) {
    New-Item -ItemType Directory -Path $logsDir -Force | Out-Null
}

$env:PYTHONPATH = $AppPath
$appHost = Get-EnvValue -Key "APP_HOST" -Default "127.0.0.1"
$appPort = Get-EnvValue -Key "APP_PORT" -Default "8504"
$venvPython = Join-Path $AppPath ".venv\Scripts\python.exe"
$logFile = Join-Path $logsDir "wally_web.log"

$ErrorActionPreference = "Continue"
& "$venvPython" -m streamlit run "app.py" --server.address $appHost --server.port $appPort --server.headless true > "$logFile" 2>&1


