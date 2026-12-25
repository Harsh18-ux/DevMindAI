$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".\venv\Scripts\uvicorn.exe")) {
    Write-Host "Virtual environment not found. Run: python -m venv venv; .\venv\Scripts\pip install -r requirements.txt" -ForegroundColor Red
    exit 1
}

Write-Host "Starting DevMind AI v5.0 Multi-User Web App at http://127.0.0.1:8000/web ..." -ForegroundColor Cyan
.\venv\Scripts\uvicorn.exe app.api:app --reload --host 127.0.0.1 --port 8000
