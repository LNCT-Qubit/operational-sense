$ErrorActionPreference = 'Stop'

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$AiDir = Join-Path $Root 'services\ai-engine'
$BackendDir = Join-Path $Root 'services\backend'
$WebDir = Join-Path $Root 'apps\web'
$UploadsDir = Join-Path $BackendDir 'var\uploads'

if (-not (Test-Path $UploadsDir)) {
  New-Item -ItemType Directory -Path $UploadsDir -Force | Out-Null
}

# 1. Check PostgreSQL reachability (defaults to 127.0.0.1:5432)
$pgHost = '127.0.0.1'
$pgPort = 5432
$backendEnv = Join-Path $BackendDir '.env'
if (Test-Path $backendEnv) {
  $dbLine = Get-Content $backendEnv | Where-Object { $_ -match '^DATABASE_URL=' } | Select-Object -First 1
  if ($dbLine -match '@([^:/]+):(\d+)/') {
    $pgHost = $Matches[1]
    $pgPort = [int]$Matches[2]
  }
}

$tcp = New-Object System.Net.Sockets.TcpClient
try {
  $async = $tcp.BeginConnect($pgHost, $pgPort, $null, $null)
  if (-not $async.AsyncWaitHandle.WaitOne(2000, $false)) {
    throw "Connection timed out"
  }
  $tcp.EndConnect($async)
  Write-Host "[OK] PostgreSQL is reachable at ${pgHost}:${pgPort}" -ForegroundColor Green
} catch {
  Write-Host "[WARN] PostgreSQL is NOT reachable at ${pgHost}:${pgPort}." -ForegroundColor Yellow
  Write-Host "       Start your Windows PostgreSQL service (or Docker opsense-db) before using API routes." -ForegroundColor Yellow
} finally {
  $tcp.Close()
}

# 2. Resolve Python executable (.venv if present, otherwise system python)
$venvPython = Join-Path $AiDir '.venv\Scripts\python.exe'
$pythonExe = if (Test-Path $venvPython) { $venvPython } else { 'python' }

# Align AI engine audio root with backend upload directory and disable slow hf-xet downloads
$env:TRANSCRIPTION_AUDIO_ROOT = $UploadsDir
$env:HF_HUB_DISABLE_XET = '1'

Write-Host ""
Write-Host "Starting Operational Sense services..." -ForegroundColor Cyan
Write-Host "  - AI Engine : http://127.0.0.1:8000/health"
Write-Host "  - Backend   : http://localhost:3000/health"
Write-Host "  - Frontend  : http://localhost:5173"
Write-Host "Press Ctrl+C to stop all services." -ForegroundColor DarkGray
Write-Host ""

$procs = @()
try {
  $procs += Start-Process -FilePath $pythonExe -ArgumentList '-m', 'app.transcription.server' -WorkingDirectory $AiDir -NoNewWindow -PassThru
  $procs += Start-Process -FilePath 'npm.cmd' -ArgumentList 'run', 'dev' -WorkingDirectory $BackendDir -NoNewWindow -PassThru
  $procs += Start-Process -FilePath 'npm.cmd' -ArgumentList 'run', 'dev' -WorkingDirectory $WebDir -NoNewWindow -PassThru

  while ($true) {
    Start-Sleep -Seconds 1
    foreach ($p in $procs) {
      if ($p.HasExited) {
        Write-Host "[WARN] Process $($p.Id) exited with code $($p.ExitCode)." -ForegroundColor Yellow
      }
    }
    if (($procs | Where-Object { -not $_.HasExited }).Count -eq 0) {
      break
    }
  }
} finally {
  Write-Host "`nStopping all Operational Sense services..." -ForegroundColor Cyan
  foreach ($p in $procs) {
    if ($p -and -not $p.HasExited) {
      & taskkill /T /F /PID $p.Id 2>$null | Out-Null
    }
  }
}
