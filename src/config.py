"""Central configuration, API key validation, and error helpers for DevMind AI."""

from __future__ import annotations

import contextvars
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from dotenv import dotenv_values

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_PATH = PROJECT_ROOT / "data"
CHROMA_PATH = PROJECT_ROOT / "chroma_db"
ENV_PATH = PROJECT_ROOT / ".env"


# Keep credentials out of process-global environment mutations. Settings other
# than the key take effect on restart.
def _dotenv() -> dict:
    try:
        return dotenv_values(ENV_PATH, encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return {}


_settings = _dotenv()
_settings.pop("GOOGLE_API_KEY", None)


def _setting(name: str, default: str) -> str:
    return (os.getenv(name, _settings.get(name) or "") or "").strip() or default


class ConfigurationError(ValueError):
    """A local setting must be fixed before making a provider request."""


def _read_int_env(name: str, default: int, minimum: int = 1) -> int:
    raw = _setting(name, "")
    if not raw:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        return default


COLLECTION_NAME = _setting("CHROMA_COLLECTION_NAME", "devmind_docs")
GEMINI_CHAT_MODEL = _setting("GEMINI_CHAT_MODEL", "gemini-3.5-flash-lite").removeprefix("models/")
GEMINI_EMBEDDING_MODEL = _setting("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001").removeprefix(
    "models/"
)
CHAT_HISTORY_MAX_MESSAGES = _read_int_env("CHAT_HISTORY_MAX_MESSAGES", 12, minimum=2)
DEFAULT_RETRIEVAL_K = _read_int_env("RAG_TOP_K", 4, minimum=1)
MAX_UPLOAD_SIZE_MB = _read_int_env("MAX_UPLOAD_SIZE_MB", 50, minimum=1)
MAX_UPLOAD_SIZE_BYTES = MAX_UPLOAD_SIZE_MB * 1024 * 1024
UI_SESSION_REQUEST_LIMIT = _read_int_env("UI_SESSION_REQUEST_LIMIT", 20, minimum=1)

_api_key_override: contextvars.ContextVar[str] = contextvars.ContextVar(
    "devmind_api_key_override", default=""
)


@contextmanager
def api_key_override(key: str) -> Iterator[None]:
    """Temporarily override GOOGLE_API_KEY in the current execution context only."""
    cleaned = (key or "").strip()
    if not cleaned:
        yield
        return
    token = _api_key_override.set(cleaned)
    try:
        yield
    finally:
        _api_key_override.reset(token)

_PLACEHOLDER_KEYS = {
    "",
    "your_gemini_api_key_here",
    "your_api_key_here",
    "your_key_here",
    "replace_me",
    "changeme",
    "insert_api_key_here",
    "gemini_api_key",
    "google_api_key",
    "none",
    "null",
    "demo",
    "test",
}

_KEY_PATTERN = re.compile(r"(?:AIza|AQ\.)[0-9A-Za-z_-]{16,}")


def _read_streamlit_secret(name: str) -> str:
    """Safely read a secret from Streamlit Cloud st.secrets when available."""
    try:
        import streamlit as st
        from streamlit.runtime.scriptrunner import get_script_run_ctx

        if get_script_run_ctx(suppress_warning=True) is None:
            return ""
        val = st.secrets.get(name, "")
        return str(val).strip() if val is not None else ""
    except Exception:
        return ""


def get_google_api_key() -> str:
    """Return GOOGLE_API_KEY from context override, env/.env, or Streamlit secrets."""
    override = _api_key_override.get().strip()
    if override:
        return override
    if "GOOGLE_API_KEY" in os.environ:
        return os.environ["GOOGLE_API_KEY"].strip()
    local_key = _dotenv().get("GOOGLE_API_KEY")
    if local_key is not None:
        return local_key.strip()
    return _read_streamlit_secret("GOOGLE_API_KEY")


def validate_api_key_format(key: str) -> tuple[bool, str]:
    """Validate that a Gemini API key string looks real (offline check)."""
    cleaned = (key or "").strip()
    lowered = cleaned.lower()

    if not cleaned:
        return False, "GOOGLE_API_KEY is empty. Add your Gemini API key to .env."
    if lowered in _PLACEHOLDER_KEYS or (cleaned.startswith("<") and cleaned.endswith(">")):
        return (
            False,
            "GOOGLE_API_KEY is still set to a placeholder value. "
            "Open .env in the project root and paste your real Gemini API key.",
        )
    if any(ch.isspace() for ch in cleaned):
        return (
            False,
            "GOOGLE_API_KEY contains whitespace. Remove spaces or line breaks in .env.",
        )
    if lowered.startswith(("your_", "replace_", "example_", "xxx")):
        return (
            False,
            "GOOGLE_API_KEY appears to be a placeholder. Replace it with a real Gemini API key.",
        )
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", cleaned):
        return False, "GOOGLE_API_KEY contains invalid characters."
    if len(cleaned) < 15:
        return (
            False,
            "GOOGLE_API_KEY looks too short to be valid. Verify the full key from Google AI Studio.",
        )
    return True, "API key format looks valid."


def is_api_key_configured() -> bool:
    """Return True when a real-looking GOOGLE_API_KEY is present."""
    ok, _ = validate_api_key_format(get_google_api_key())
    return ok


def require_google_api_key() -> str:
    """Return GOOGLE_API_KEY or raise a helpful ValueError if missing or invalid."""
    key = get_google_api_key()
    ok, message = validate_api_key_format(key)
    if not ok:
        raise ConfigurationError(message)
    return key


def redact_secrets(text: str) -> str:
    """Remove the configured API key and key-like tokens from text/error strings."""
    if not text:
        return ""
    sanitized = str(text)
    current_key = get_google_api_key()
    if current_key and len(current_key) >= 10:
        sanitized = sanitized.replace(current_key, "[REDACTED_API_KEY]")
    sanitized = _KEY_PATTERN.sub("[REDACTED_API_KEY]", sanitized)
    return re.sub(
        r"(?i)((?:api[_-]?key|key|authorization)\s*[=:]\s*(?:bearer\s+)?)[^\s&,'\"}]+",
        r"\1[REDACTED_API_KEY]",
        sanitized,
    )


def classify_api_error(exc: Exception) -> dict[str, str]:
    """Map Gemini/Chroma/network exceptions to clear, redacted user-facing messages."""
    raw = redact_secrets(str(exc))
    if isinstance(exc, ConfigurationError):
        return {"kind": "configuration", "message": raw}
    low = raw.lower()

    if any(
        tok in low
        for tok in ("api_key_invalid", "invalid api key", "api key not valid", "401", "unauthenticated")
    ):
        return {
            "kind": "invalid_key",
            "message": "Your GOOGLE_API_KEY was rejected by the Gemini API. Verify it in Google AI Studio and update .env.",
        }
    if any(tok in low for tok in ("permission_denied", "403", "forbidden")):
        return {
            "kind": "permission_denied",
            "message": "Access denied by the Gemini API. Check that your API key has permission for the configured model.",
        }
    if any(
        tok in low for tok in ("resource_exhausted", "429", "quota", "rate limit", "too many requests")
    ):
        return {
            "kind": "quota",
            "message": "Gemini API quota or rate limit exceeded. Wait a moment and retry, or check your quota in Google AI Studio.",
        }
    if any(tok in low for tok in ("not_found", "404", "model not found", "is not supported")):
        return {
            "kind": "model_not_found",
            "message": (
                f"Configured model was not found or is unsupported "
                f"(chat={GEMINI_CHAT_MODEL}, embedding={GEMINI_EMBEDDING_MODEL}). "
            ),
        }
    if any(tok in low for tok in ("timed out", "timeout", "deadline exceeded")):
        return {
            "kind": "timeout",
            "message": "The request to the Gemini API timed out. Check your connection and try again.",
        }
    if any(
        tok in low
        for tok in (
            "connection error",
            "name or service not known",
            "nodename nor servname",
            "network",
            "unreachable",
            "failed to establish",
        )
    ):
        return {
            "kind": "network",
            "message": "Could not reach the Gemini API. Verify your internet connection and firewall settings.",
        }
    return {
        "kind": "unknown",
        "message": raw[:400] or type(exc).__name__,
    }


def validate_api_key_live() -> dict[str, Any]:
    """Perform a live check against Gemini API to verify key and model availability."""
    key = get_google_api_key()
    ok, message = validate_api_key_format(key)
    if not ok:
        return {
            "ok": False,
            "kind": "format_error",
            "message": message,
            "chat_model": GEMINI_CHAT_MODEL,
            "chat_model_available": False,
            "embedding_model": GEMINI_EMBEDDING_MODEL,
            "embedding_model_available": False,
        }

    try:
        from google import genai

        with genai.Client(api_key=key, http_options={"timeout": 15000}) as client:
            actions = {
                model.name.removeprefix("models/"): set(model.supported_actions or [])
                for model in client.models.list()
                if model.name
            }
        chat_ok = "generateContent" in actions.get(GEMINI_CHAT_MODEL, set())
        emb_ok = "embedContent" in actions.get(GEMINI_EMBEDDING_MODEL, set())
        missing = []
        if not chat_ok:
            missing.append(f"{GEMINI_CHAT_MODEL} (generateContent)")
        if not emb_ok:
            missing.append(f"{GEMINI_EMBEDDING_MODEL} (embedContent)")
        return {
            "ok": not missing,
            "kind": "model_not_found" if missing else "ok",
            "message": (
                "Unavailable model or operation: " + ", ".join(missing)
                if missing
                else "Gemini accepted the key and lists both model operations. Quota was not tested."
            ),
            "chat_model": GEMINI_CHAT_MODEL,
            "chat_model_available": chat_ok,
            "embedding_model": GEMINI_EMBEDDING_MODEL,
            "embedding_model_available": emb_ok,
        }
    except Exception as exc:
        classified = classify_api_error(exc)
        return {
            "ok": False,
            "kind": classified["kind"],
            "message": classified["message"],
            "chat_model": GEMINI_CHAT_MODEL,
            "chat_model_available": False,
            "embedding_model": GEMINI_EMBEDDING_MODEL,
            "embedding_model_available": False,
        }
