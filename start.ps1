$ErrorActionPreference = 'Stop'

$Root = $PSScriptRoot
$AiDir = Join-Path $Root 'services\ai-engine'
$BackendDir = Join-Path $Root 'services\backend'
$WebDir = Join-Path $Root 'apps\web'
$UploadsDir = Join-Path $BackendDir 'var\uploads'

# 1. Ensure shared upload directory exists
if (-not (Test-Path $UploadsDir)) {
  New-Item -ItemType Directory -Path $UploadsDir -Force | Out-Null
}

# 2. Auto-create missing .env files from .env.example
foreach ($dir in @($BackendDir, $AiDir, $WebDir)) {
  $envFile = Join-Path $dir '.env'
  $exampleFile = Join-Path $dir '.env.example'
  if (-not (Test-Path $envFile) -and (Test-Path $exampleFile)) {
    Copy-Item -Path $exampleFile -Destination $envFile
    Write-Host "[SETUP] Created $envFile from .env.example" -ForegroundColor Cyan
  }
}

# 3. Auto-install missing Node.js and Python dependencies
foreach ($nodeDir in @($BackendDir, $WebDir)) {
  if (-not (Test-Path (Join-Path $nodeDir 'node_modules'))) {
    Write-Host "[SETUP] Installing npm packages in $nodeDir..." -ForegroundColor Cyan
    Push-Location $nodeDir
    try {
      & npm.cmd install
    } finally {
      Pop-Location
    }
  }
}

$venvPython = Join-Path $AiDir '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPython) -and (Get-Command python -ErrorAction SilentlyContinue)) {
  Write-Host "[SETUP] Creating Python virtual environment in $AiDir\.venv..." -ForegroundColor Cyan
  Push-Location $AiDir
  try {
    & python -m venv .venv
    $reqFile = Join-Path $AiDir 'requirements.txt'
    if (Test-Path $reqFile) {
      & $venvPython -m pip install -r $reqFile
    } else {
      & $venvPython -m pip install faster-whisper python-dotenv
    }
  } finally {
    Pop-Location
  }
}
$pythonExe = if (Test-Path $venvPython) { $venvPython } else { 'python' }

# 4. Check PostgreSQL reachability (defaults to 127.0.0.1:5432, or reads DATABASE_URL from services/backend/.env)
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

$pgReachable = $false
$tcp = New-Object System.Net.Sockets.TcpClient
try {
  $async = $tcp.BeginConnect($pgHost, $pgPort, $null, $null)
  if (-not $async.AsyncWaitHandle.WaitOne(2000, $false)) {
    throw 'Connection timed out'
  }
  $tcp.EndConnect($async)
  $pgReachable = $true
  Write-Host "[OK] PostgreSQL is reachable at ${pgHost}:${pgPort}" -ForegroundColor Green
} catch {
  Write-Host "[WARN] PostgreSQL is NOT reachable at ${pgHost}:${pgPort}." -ForegroundColor Yellow
  Write-Host '       Please start your local PostgreSQL service (or Docker opsense-db) before using API routes.' -ForegroundColor Yellow
} finally {
  $tcp.Close()
}

$setupDbScript = Join-Path $Root 'database\scripts\setup_local_db.ps1'
if ($pgReachable -and (Test-Path $setupDbScript)) {
  $psqlCmd = Get-Command psql -ErrorAction SilentlyContinue
  $dbExists = $false
  if ($psqlCmd) {
    $checkOut = & psql -h $pgHost -p $pgPort -U postgres -tAc "SELECT 1 FROM pg_database WHERE datname='opsense'" 2>$null
    $dbExists = ($checkOut -and $checkOut.Trim() -eq '1')
  }
  if (-not $dbExists) {
    Write-Host '[SETUP] Initializing opsense database...' -ForegroundColor Cyan
    & powershell -ExecutionPolicy Bypass -File $setupDbScript
  }
}

# 5. Align AI engine audio root with shared upload directory and disable slow hf-xet downloads
$env:TRANSCRIPTION_AUDIO_ROOT = $UploadsDir
$env:HF_HUB_DISABLE_XET = '1'

Write-Host ''
Write-Host 'Starting Operational Sense services...' -ForegroundColor Cyan
Write-Host '  - AI Engine : http://127.0.0.1:8000/health'
Write-Host '  - Backend   : http://127.0.0.1:3000/health'
Write-Host '  - Frontend  : http://localhost:5173'
Write-Host 'Press Ctrl+C to stop all services.' -ForegroundColor DarkGray
Write-Host ''

$procs = @()
try {
  $procs += Start-Process -FilePath $pythonExe -ArgumentList '-m', 'app.transcription.server' -WorkingDirectory $AiDir -NoNewWindow -PassThru
  $procs += Start-Process -FilePath 'npm.cmd' -ArgumentList 'run', 'dev' -WorkingDirectory $BackendDir -NoNewWindow -PassThru
  $procs += Start-Process -FilePath 'npm.cmd' -ArgumentList 'run', 'dev' -WorkingDirectory $WebDir -NoNewWindow -PassThru

  $browserOpened = $false
  $startTime = Get-Date
  while ($true) {
    if (-not $browserOpened -and ((Get-Date) - $startTime).TotalSeconds -ge 2) {
      try {
        $resp = Invoke-WebRequest -Uri 'http://localhost:5173' -UseBasicParsing -TimeoutSec 2
        if ($resp.StatusCode -eq 200) {
          Start-Process 'http://localhost:5173'
          $browserOpened = $true
        }
      } catch {
        # Frontend still starting
      }
    }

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
