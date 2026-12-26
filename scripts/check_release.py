"""Lightweight CI guard for pinned imports and accidental credential or data commits."""

import importlib
import re
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=True).stdout


def main():
    pins = {}
    for raw in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            name, pin = line.split("==")
            if version(name) != pin:
                raise SystemExit(f"Install the pinned version of {name}.")
            pins[name] = pin

    for module in (
        "app.api",
        "src.config",
        "src.rag",
        "src.agent",
        "src.desktop_agent",
        "streamlit",
        "python_multipart",
        "PIL.ImageGrab",
    ):
        importlib.import_module(module)

    candidates = [
        ".env",
        ".env.local",
        ".streamlit/secrets.toml",
        "data/private.PdF",
        "data/nested/example.pdf",
        "chroma_db/chroma.sqlite3",
        "data_store/devmind_users.sqlite3",
        "data/ws_1/example.pdf",
        "logs/desktop_agent.jsonl",
        "credentials.json",
        "service-account.json",
        "venv/pyvenv.cfg",
    ]
    ignored = git("check-ignore", "--no-index", "--", *candidates).decode().splitlines()
    if set(ignored) != set(candidates):
        raise SystemExit(f"Missing ignore patterns for {set(candidates) - set(ignored)}")
    tracked = set(git("ls-files", "-z").decode().split("\0"))
    new = set(git("ls-files", "--others", "--exclude-standard", "-z").decode().split("\0"))
    forbidden = re.compile(
        r"(^|/)(?:\.env(?:\..*)?|.*\.env|secrets\.toml|.*\.(?:key|pem|pfx|p12)|"
        r"(?:credentials|service[_-]account).*\.json)$|^(?:chroma_db|data_store|logs|data|\.?venv)/",
        re.IGNORECASE,
    )
    # Report only paths. Never echo the detected value to CI output.
    token = re.compile(rb"(?:AIza|AQ\.)[A-Za-z0-9_-]{24,}|-----BEGIN (?:RSA |EC )?PRIVATE KEY-----")
    for name in tracked | new:
        if not name:
            continue
        if forbidden.search(name) and name not in {".env.example", "data/README.txt"}:
            raise SystemExit(f"Private path in Git index: {name}")
        path = ROOT / name
        if path.is_symlink():
            continue
        if (name in tracked and token.search(git("show", f":{name}"))) or (
            path.is_file() and token.search(path.read_bytes())
        ):
            raise SystemExit(f"Possible secret in {name}. Inspect locally before publishing.")
    print(f"{len(pins)} pins match. Imports, ignored paths and release file checks passed.")


if __name__ == "__main__":
    main()
