$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".\venv\Scripts\uvicorn.exe")) {
    Write-Host "Virtual environment not found. Run: python -m venv venv; .\venv\Scripts\pip install -r requirements.txt" -ForegroundColor Red
    exit 1
}

Write-Host "Starting DevMind AI FastAPI server at http://localhost:8000/docs ..." -ForegroundColor Cyan
.\venv\Scripts\python.exe -m uvicorn app.api:app --reload --host 127.0.0.1 --port 8000
