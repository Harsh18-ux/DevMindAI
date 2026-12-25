param(
    [string]$Root = $PSScriptRoot
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".\venv\Scripts\python.exe")) {
    Write-Host "Virtual environment not found. Run: python -m venv venv; .\venv\Scripts\pip install -r requirements.txt" -ForegroundColor Red
    exit 1
}

Write-Host "Starting DevMind AI Local Desktop Agent (Phase 1: Read & See)..." -ForegroundColor Cyan
.\venv\Scripts\python.exe -m src.desktop_agent "$Root"
