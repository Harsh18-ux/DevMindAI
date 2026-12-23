FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install pinned dependencies first for optimal layer caching
COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

# Copy application source (secrets, venv, local uploads, and chroma_db are excluded via .dockerignore)
COPY app/ ./app/
COPY src/ ./src/
COPY .streamlit/ ./.streamlit/
COPY data/README.txt ./data/README.txt

# Ensure persistent directories exist
RUN mkdir -p /app/data /app/chroma_db

EXPOSE 8501 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health').read()" || exit 1

# Default entrypoint runs the Streamlit UI.
# Override for FastAPI: uvicorn app.api:app --host 0.0.0.0 --port 8000
CMD ["streamlit", "run", "app/ui.py", "--server.port=8501", "--server.address=0.0.0.0"]
