$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".\venv\Scripts\streamlit.exe")) {
    Write-Host "Virtual environment not found. Run: python -m venv venv; .\venv\Scripts\pip install -r requirements.txt" -ForegroundColor Red
    exit 1
}

Write-Host "Starting DevMind AI Eval Dashboard at http://localhost:8502 ..." -ForegroundColor Cyan
.\venv\Scripts\streamlit.exe run app/eval_dashboard.py --server.port 8502
