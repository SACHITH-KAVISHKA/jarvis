# ============================================================
# JARVIS - set up (first run) and start the desktop assistant.
#   Double-click start-jarvis.bat, or:
#   powershell -ExecutionPolicy Bypass -File .\start-jarvis.ps1 [-Web]
#   -Web  also starts the web chat/history UI at http://localhost:5173
# ============================================================
param([switch]$Web)

# Native tools (pip, alembic) write progress to stderr; in PowerShell 5.1 that would
# abort under 'Stop'. We check $LASTEXITCODE explicitly instead.
$ErrorActionPreference = 'Continue'
$root     = $PSScriptRoot
$backend  = Join-Path $root 'backend'
$desktop  = Join-Path $root 'desktop'
$frontend = Join-Path $root 'frontend'
$venvPy   = Join-Path $backend '.venv\Scripts\python.exe'
$venvPyw  = Join-Path $backend '.venv\Scripts\pythonw.exe'

function Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }
function Ok($msg)   { Write-Host "    $msg" -ForegroundColor Green }
function Warn($msg) { Write-Host "    $msg" -ForegroundColor Yellow }
function Fail($msg) { Write-Host "    $msg" -ForegroundColor Red; Read-Host 'Press Enter to close'; exit 1 }

Write-Host ''
Write-Host '  J A R V I S' -ForegroundColor White
Write-Host ''

# ---- 1. MySQL -------------------------------------------------------------
Step 'Checking MySQL'
$mysql = Get-Service -Name 'MySQL*' -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $mysql) {
    Warn 'No MySQL Windows service found. Make sure MySQL 8 is running on 127.0.0.1:3306.'
} elseif ($mysql.Status -ne 'Running') {
    try { Start-Service $mysql.Name -ErrorAction Stop; Ok "Started $($mysql.Name)" }
    catch { Fail "MySQL service '$($mysql.Name)' is stopped. Open PowerShell as Administrator and run: Start-Service $($mysql.Name)" }
} else { Ok "$($mysql.Name) is running" }

# ---- 2. Configuration -----------------------------------------------------
Step 'Checking configuration'
$envFile = Join-Path $backend '.env'
if (-not (Test-Path $envFile)) {
    Copy-Item (Join-Path $root '.env.example') $envFile
    Warn 'Created backend\.env from .env.example - set DATABASE_URL and AI_API_KEY in it.'
}
$envText = Get-Content $envFile -Raw
if ($envText -match '(?m)^AI_API_KEY=\s*$' -and $envText -notmatch '(?m)^AI_PROVIDER=mock') {
    Warn 'AI_API_KEY is empty: JARVIS will start, but cannot act until you add a key to backend\.env'
    Warn 'Free Gemini key: https://aistudio.google.com/apikey'
} else { Ok 'backend\.env found' }

# ---- 3. Python packages (reinstalled only when requirements change) -------
Step 'Preparing Python environment'
if (-not (Test-Path $venvPy)) {
    Ok 'Creating Python virtual environment...'
    python -m venv (Join-Path $backend '.venv')
    if ($LASTEXITCODE) { Fail 'Could not create the virtual environment. Is Python 3.10+ installed and on PATH?' }
}
$reqFiles = @((Join-Path $backend 'requirements.txt'), (Join-Path $desktop 'requirements.txt'))
$stamp    = Join-Path $backend '.venv\.requirements.sha256'
$reqHash  = ($reqFiles | ForEach-Object { (Get-FileHash $_ -Algorithm SHA256).Hash }) -join ''
if (-not (Test-Path $stamp) -or (Get-Content $stamp) -ne $reqHash) {
    Ok 'Installing Python packages (first run or requirements changed; this can take a while)...'
    & $venvPy -m pip install -q --disable-pip-version-check -r $reqFiles[0] -r $reqFiles[1]
    if ($LASTEXITCODE) { Fail 'pip install failed - see the output above. Check your internet connection and run again.' }
    Set-Content -Path $stamp -Value $reqHash
}
Ok 'Python packages ready'

# ---- 4. Database migrations -----------------------------------------------
Step 'Applying database migrations'
Push-Location $backend
& $venvPy -m alembic upgrade head 2>&1 | Where-Object { $_ -match 'Running upgrade|Error|error' } | ForEach-Object { Write-Host "    $_" }
$migrateCode = $LASTEXITCODE
Pop-Location
if ($migrateCode) { Fail 'Migrations failed. Check DATABASE_URL in backend\.env and that the "jarvis" database exists.' }
Ok 'Database schema up to date'

# ---- 5. Shortcuts (first run) ---------------------------------------------
Step 'Checking shortcuts'
$desktopLnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'JARVIS.lnk'
$startLnk   = Join-Path ([Environment]::GetFolderPath('Programs')) 'JARVIS.lnk'
if (-not (Test-Path $desktopLnk) -or -not (Test-Path $startLnk)) {
    Push-Location $desktop
    & $venvPy -c "from jarvis_desktop.winplatform import create_shortcut, ensure_icon_file; from pathlib import Path; import sys; ico = ensure_icon_file(); [create_shortcut(Path(p), icon=ico) for p in sys.argv[1:]]" $desktopLnk $startLnk
    Pop-Location
    if ($LASTEXITCODE) { Warn 'Could not create shortcuts (not critical).' } else { Ok 'Added JARVIS to your Desktop and Start Menu' }
} else { Ok 'Shortcuts present' }

# ---- 6. Optional web UI ----------------------------------------------------
if ($Web) {
    Step 'Starting web chat UI'
    if (-not (Test-Path (Join-Path $frontend 'node_modules'))) {
        Push-Location $frontend; npm install --no-audit --no-fund; Pop-Location
    }
    if (-not (Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue)) {
        $frontendCmd = "`$host.UI.RawUI.WindowTitle = 'JARVIS - web UI'; Set-Location '$frontend'; npm run dev"
        Start-Process powershell -ArgumentList '-NoExit', '-Command', $frontendCmd -WindowStyle Minimized
    }
    Ok 'Web UI: http://localhost:5173'
}

# ---- 7. Launch the desktop assistant ---------------------------------------
Step 'Starting JARVIS'
Start-Process -FilePath $venvPyw -ArgumentList '-m', 'jarvis_desktop' -WorkingDirectory $desktop
Ok 'JARVIS is starting: look for the orb in the bottom-right corner and the tray icon.'
Write-Host ''
Write-Host '  Say "Hey Jarvis", press Ctrl+Alt+J, or type in the box.' -ForegroundColor Green
Write-Host '  Next time, just use the JARVIS shortcut on your Desktop.' -ForegroundColor Gray
Write-Host ''
Start-Sleep -Seconds 4
