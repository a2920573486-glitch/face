$ErrorActionPreference = 'Stop'

$ProjectRoot = $PSScriptRoot
$PythonExe = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
$RuntimeDir = Join-Path $ProjectRoot 'data\runtime'
$LogsDir = Join-Path $RuntimeDir 'logs'
$StdOutLog = Join-Path $LogsDir 'server.stdout.log'
$StdErrLog = Join-Path $LogsDir 'server.stderr.log'
$PidFile = Join-Path $RuntimeDir 'server.pid'

New-Item -ItemType Directory -Force -Path $LogsDir | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $ProjectRoot 'data\insightface') | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $RuntimeDir 'tmp') | Out-Null

if (-not (Test-Path $PythonExe)) {
    throw ".venv 未找到，请先在 $ProjectRoot 安装运行环境"
}

$env:PYTHONPATH = $ProjectRoot
$env:INSIGHTFACE_HOME = Join-Path $ProjectRoot 'data\insightface'
$env:TMP = Join-Path $RuntimeDir 'tmp'
$env:TEMP = $env:TMP

if (Test-Path $PidFile) {
    $oldPid = Get-Content $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($oldPid) {
        try {
            $existing = Get-Process -Id ([int]$oldPid) -ErrorAction Stop
            if ($existing) {
                exit 0
            }
        } catch {
            Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
        }
    }
}

$proc = Start-Process -FilePath $PythonExe `
    -WorkingDirectory $ProjectRoot `
    -ArgumentList @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000') `
    -WindowStyle Hidden `
    -RedirectStandardOutput $StdOutLog `
    -RedirectStandardError $StdErrLog `
    -PassThru

$proc.Id | Set-Content -Path $PidFile -Encoding ASCII
