$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".\venv\Scripts\streamlit.exe")) {
    Write-Host "Virtual environment not found. Run: python -m venv venv; .\venv\Scripts\pip install -r requirements.txt" -ForegroundColor Red
    exit 1
}

Write-Host "Starting DevMind AI Streamlit UI at http://localhost:8501 ..." -ForegroundColor Cyan
.\venv\Scripts\python.exe -m streamlit run app/ui.py --server.address 127.0.0.1
