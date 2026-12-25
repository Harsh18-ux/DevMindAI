# Contributing to DevMind AI

Thank you for helping improve DevMind AI!

## Local Setup
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env  # Add your local GOOGLE_API_KEY
```

## Before Opening a Pull Request
1. Run the offline evaluation suite (unit tests, security guardrails, RAG eval, and regression benchmark):
   ```powershell
   .\venv\Scripts\python.exe -m evals.eval_suite
   ```
2. Run the release & secret hygiene guard:
   ```powershell
   .\venv\Scripts\python.exe scripts\check_release.py
   ```
3. Never commit `.env`, API keys, uploaded PDFs, `chroma_db/`, `logs/`, or screenshots.
4. Keep changes modular and include automated tests for new behavior.
