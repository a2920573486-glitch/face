$ErrorActionPreference = 'Stop'

$ProjectRoot = $PSScriptRoot
$RuntimeDir = Join-Path $ProjectRoot 'data\runtime'
$PidFile = Join-Path $RuntimeDir 'server.pid'

if (-not (Test-Path $PidFile)) {
    exit 0
}

$pidText = Get-Content $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $pidText) {
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    exit 0
}

try {
    $proc = Get-Process -Id ([int]$pidText) -ErrorAction Stop
    Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
} catch {
}

Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
