# ============================================
# PBI Score - Server Startup Script
# ============================================
# Usage:
#   .\start-server.ps1            → Start on default port 8001
#   .\start-server.ps1 -Port 3000 → Start on custom port
# ============================================

param(
    [int]$Port = 8001
)

$ProjectRoot = $PSScriptRoot
$VenvActivate = Join-Path $ProjectRoot "venv\Scripts\Activate.ps1"

Write-Host ""
Write-Host "  ╔══════════════════════════════════════╗" -ForegroundColor Cyan
Write-Host "  ║        🚀 PBI Score Server           ║" -ForegroundColor Cyan
Write-Host "  ╚══════════════════════════════════════╝" -ForegroundColor Cyan
Write-Host ""

# Check venv exists
if (-Not (Test-Path $VenvActivate)) {
    Write-Host "  ❌ Virtual environment not found!" -ForegroundColor Red
    Write-Host "  Expected: $VenvActivate" -ForegroundColor Yellow
    Write-Host "  Run: python -m venv venv" -ForegroundColor Yellow
    exit 1
}

# Activate venv
Write-Host "  ⚡ Activating virtual environment..." -ForegroundColor Yellow
. $VenvActivate

# Check if port is already in use
$portInUse = Get-NetTCPConnection -LocalPort $Port -ErrorAction SilentlyContinue
if ($portInUse) {
    Write-Host "  ⚠️  Port $Port is already in use!" -ForegroundColor Yellow
    Write-Host "  Try: .\start-server.ps1 -Port $($Port + 1)" -ForegroundColor Yellow
    exit 1
}

Write-Host "  ✅ Starting server on port $Port..." -ForegroundColor Green
Write-Host "  🌐 URL: http://localhost:$Port" -ForegroundColor Cyan
Write-Host "  📁 Project: $ProjectRoot" -ForegroundColor DarkGray
Write-Host "  🔄 Hot-reload: enabled" -ForegroundColor DarkGray
Write-Host ""
Write-Host "  Press Ctrl+C to stop the server" -ForegroundColor DarkGray
Write-Host "  ────────────────────────────────────────" -ForegroundColor DarkGray
Write-Host ""

# Start uvicorn with hot-reload
Set-Location $ProjectRoot
python -m uvicorn app.main:app --host 0.0.0.0 --port $Port --reload
