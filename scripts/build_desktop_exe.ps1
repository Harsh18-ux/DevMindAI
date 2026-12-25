$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot\..

if (-not (Test-Path ".\venv\Scripts\python.exe")) {
    Write-Host "Virtual environment not found." -ForegroundColor Red
    exit 1
}

& .\venv\Scripts\python.exe -c "import PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "PyInstaller is optional and not installed yet." -ForegroundColor Yellow
    Write-Host "Install it locally with: .\venv\Scripts\pip.exe install pyinstaller" -ForegroundColor Cyan
    exit 1
}

Write-Host "Building standalone DevMind Desktop Agent executable (excludes .env, chroma_db, logs)..." -ForegroundColor Cyan
.\venv\Scripts\pyinstaller.exe `
    --onefile `
    --name DevMindDesktopAgent `
    --clean `
    --noconfirm `
    --exclude-module pytest `
    src/desktop_agent.py

Write-Host "Done! Executable output: dist\DevMindDesktopAgent.exe" -ForegroundColor Green
Write-Host "Note: Place your .env alongside the folder or set GOOGLE_API_KEY in Windows Environment Variables." -ForegroundColor Gray
