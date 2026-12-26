FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install pinned dependencies first for optimal layer caching
COPY requirements.txt .
RUN python -m pip install -r requirements.txt && python -m pip check

# Copy application source (secrets, venv, local uploads, and chroma_db are excluded via .dockerignore)
COPY app/__init__.py app/api.py app/ui.py app/healthcheck.py ./app/
COPY app/assets/orion_release_notes.pdf ./app/assets/orion_release_notes.pdf
COPY src/__init__.py src/config.py src/rag.py src/agent.py ./src/
COPY src/auth.py src/workspaces.py src/bookmarks.py src/export.py src/prompts.py src/telemetry.py ./src/
COPY src/playbooks.py src/planner.py src/desktop_agent.py ./src/
COPY frontend/index.html frontend/styles.css frontend/app.js ./frontend/
COPY .streamlit/config.toml ./.streamlit/config.toml
COPY data/README.txt ./data/README.txt

# Ensure persistent directories exist
RUN useradd --create-home --uid 10001 devmind && mkdir -p /app/data /app/chroma_db /app/logs /app/data_store \
    && chown -R devmind:devmind /app/data /app/chroma_db /app/logs /app/data_store
USER devmind

EXPOSE 8501 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -m app.healthcheck

# Default entrypoint runs the Streamlit UI.
# Override for FastAPI: uvicorn app.api:app --host 0.0.0.0 --port 8000
CMD ["streamlit", "run", "app/ui.py", "--server.port=8501", "--server.address=0.0.0.0"]
