# Community AI Moderator — Windows startup script
# Usage: .\scripts\start.ps1

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path $PSScriptRoot -Parent
Set-Location $ProjectRoot

Write-Host "=== Community AI Moderator ===" -ForegroundColor Cyan
Write-Host "Project: $ProjectRoot"

# 1. Check Docker
try {
    docker info | Out-Null
} catch {
    Write-Host "ERROR: Docker Desktop is not running. Start Docker Desktop and retry." -ForegroundColor Red
    exit 1
}

# 2. Check .env
if (-not (Test-Path ".env")) {
    Write-Host "Creating .env from .env.example ..." -ForegroundColor Yellow
    Copy-Item ".env.example" ".env"
    Write-Host "IMPORTANT: Open .env and set OPENROUTER_API_KEY before continuing!" -ForegroundColor Yellow
    notepad .env
    Read-Host "Press Enter after you saved OPENROUTER_API_KEY in .env"
}

$envContent = Get-Content ".env" -Raw
if ($envContent -notmatch "OPENROUTER_API_KEY=\s*\S+" -or $envContent -match "OPENROUTER_API_KEY=your_openrouter") {
    Write-Host "WARNING: OPENROUTER_API_KEY looks unset in .env" -ForegroundColor Yellow
}

# 3. Build & start core services (without Telegram bot)
Write-Host "`nBuilding images (first run takes 3-5 min)..." -ForegroundColor Cyan
# Rebuild after requirements.txt changes (psycopg2-binary etc.)
docker compose build api worker beat bot

Write-Host "Starting postgres, redis, api, worker, beat..." -ForegroundColor Cyan
docker compose up -d postgres redis api worker beat bot

# 4. Wait for API
Write-Host "Waiting for API healthcheck..." -ForegroundColor Cyan
$ready = $false
for ($i = 1; $i -le 30; $i++) {
    try {
        $resp = Invoke-RestMethod -Uri "http://localhost:8000/health" -TimeoutSec 3
        if ($resp.status -eq "ok") { $ready = $true; break }
    } catch { Start-Sleep -Seconds 2 }
}
if (-not $ready) {
    Write-Host "API not ready yet. Check logs: docker compose logs api" -ForegroundColor Yellow
} else {
    Write-Host "API is ready: http://localhost:8000/health" -ForegroundColor Green
}

# 5. Seed violation embeddings
Write-Host "`nSeeding violation embeddings via OpenRouter API..." -ForegroundColor Cyan
docker compose exec api python scripts/seed_violations.py

# 6. Telegram bot (included in docker compose up)
docker compose up -d bot
Write-Host "Bot logs: docker compose logs -f bot" -ForegroundColor Green

Write-Host "`n=== Done ===" -ForegroundColor Green
Write-Host "API docs:  http://localhost:8000/docs"
Write-Host "Logs:      docker compose logs -f api"
Write-Host "Stop all:  docker compose down"