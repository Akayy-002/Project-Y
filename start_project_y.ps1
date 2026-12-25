# One-click startup launcher for Project Y (v1)
$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RootDir

# 1. Activate .venv if present
$VenvActivate = Join-Path $RootDir ".venv\Scripts\Activate.ps1"
if (Test-Path $VenvActivate) {
    Write-Host "[Project Y] Activating .venv..." -ForegroundColor Cyan
    & $VenvActivate
} else {
    Write-Host "[Project Y] No .venv found; using system Python." -ForegroundColor Yellow
}

# 2. Check Ollama (127.0.0.1:11434) reachability
$ollamaOk = $false
try {
    $client = New-Object System.Net.Sockets.TcpClient
    $async = $client.BeginConnect("127.0.0.1", 11434, $null, $null)
    $ollamaOk = $async.AsyncWaitHandle.WaitOne(1200, $false) -and $client.Connected
    $client.Close()
} catch {
    $ollamaOk = $false
}

if ($ollamaOk) {
    Write-Host "[Project Y] Ollama reachable on 127.0.0.1:11434." -ForegroundColor Green
} else {
    Write-Host "[Project Y] WARNING: Ollama not reachable on 127.0.0.1:11434. Start Ollama before chatting." -ForegroundColor Yellow
}

# 3. Check if Hub port 4700 is already in use
$port4700InUse = $false
try {
    $listener = Get-NetTCPConnection -LocalPort 4700 -State Listen -ErrorAction SilentlyContinue
    if ($listener) { $port4700InUse = $true }
} catch {
    $port4700InUse = $false
}

if ($port4700InUse) {
    Write-Host "[Project Y] Hub server is already listening on port 4700; opening dashboard window." -ForegroundColor Cyan
} else {
    Write-Host "[Project Y] Starting Hub server and launching dashboard..." -ForegroundColor Cyan
}

# 4. Run launcher cleanly
python -u launch.py
