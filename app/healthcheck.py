"""Docker liveness probe for the default Streamlit or Uvicorn command."""

from pathlib import Path
from urllib.request import urlopen


def main() -> None:
    command = Path("/proc/1/cmdline").read_bytes().split(b"\0")
    api = any(arg.endswith(b"uvicorn") or arg == b"app.api:app" for arg in command)
    endpoint = "8000/health" if api else "8501/_stcore/health"
    with urlopen(f"http://127.0.0.1:{endpoint}", timeout=4) as response:
        response.read()


if __name__ == "__main__":
    main()
