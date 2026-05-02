$ErrorActionPreference = 'Stop'

$ProjectRoot = $PSScriptRoot
$RuntimeDir = Join-Path $ProjectRoot 'data\runtime'
$LogsDir = Join-Path $RuntimeDir 'logs'
$ServerCmd = Join-Path $ProjectRoot 'start_server.cmd'
$PidFile = Join-Path $RuntimeDir 'server.pid'
$HealthUrl = 'http://127.0.0.1:8000/health'
$EdgeExe = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
$StopScript = Join-Path $ProjectRoot 'stop_server.vbs'

New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null
New-Item -ItemType Directory -Force -Path $LogsDir | Out-Null

$serverRunning = $false
if (Test-Path $PidFile) {
    $pidText = (Get-Content $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    if ($pidText) {
        try {
            $proc = Get-Process -Id ([int]$pidText) -ErrorAction Stop
            $serverRunning = $null -ne $proc
        } catch {
            Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
        }
    }
}

if (-not $serverRunning) {
    Start-Process -WindowStyle Hidden -FilePath $ServerCmd | Out-Null
}

$deadline = (Get-Date).AddSeconds(45)
do {
    try {
        $response = Invoke-WebRequest -Uri $HealthUrl -UseBasicParsing -TimeoutSec 3
        if ($response.StatusCode -eq 200) {
            break
        }
    } catch {
        Start-Sleep -Milliseconds 800
    }
} while ((Get-Date) -lt $deadline)

if ((Get-Date) -ge $deadline) {
    throw "服务启动超时，请检查 $LogsDir"
}

if (-not (Test-Path $EdgeExe)) {
    Start-Process 'http://127.0.0.1:8000/'
    exit 0
}

$edgeArgs = @(
    '--app=http://127.0.0.1:8000/',
    "--user-data-dir=$($RuntimeDir)\edge-app-profile",
    '--window-size=1440,960'
)

$edgeProc = Start-Process -FilePath $EdgeExe -ArgumentList $edgeArgs -PassThru
Wait-Process -Id $edgeProc.Id

Start-Process -WindowStyle Hidden -FilePath 'wscript.exe' -ArgumentList @($StopScript) | Out-Null
