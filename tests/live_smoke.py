"""Opt-in real HTTP and Gemini smoke test. Uses only a synthetic two-page PDF."""

import io
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

import httpx
import uvicorn
from pypdf import PdfReader, PdfWriter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_smoke import _make_minimal_pdf

from app.api import app
from src import rag


def synthetic_pdf() -> bytes:
    writer = PdfWriter()
    for text in [
        "The Meridian paper archive uses cabinet F9 for receipts.",
        "Project Orion deploys on port 9132. The Orion release owner is Mira Sol.",
    ]:
        writer.add_page(PdfReader(io.BytesIO(_make_minimal_pdf(text))).pages[0])
    stream = io.BytesIO()
    writer.write(stream)
    return stream.getvalue()


def exercise(client):
    def request(method, path, **kwargs):
        response = client.request(method, path, **kwargs)
        if response.status_code != 200:
            raise RuntimeError(
                f"{path} failed with HTTP {response.status_code}. Check provider access and quota."
            )
        return response.json()

    health = request("GET", "/health?live=true")
    assert health["live_validation"]["ok"], health["live_validation"]["kind"]
    print("Models:", health["chat_model"], health["embedding_model"], flush=True)
    pdf = synthetic_pdf()
    for name, expected in (("orion.pdf", "saved"), ("alias.pdf", "duplicate")):
        data = request("POST", "/upload", files={"file": (name, pdf, "application/pdf")})
        assert data["status"] == expected, data["status"]
    first = request("POST", "/index")
    assert first["chunks"] == first["added_chunks"] == 2
    again = request("POST", "/index")
    assert again["chunks"] == 2 and again["added_chunks"] == 0
    print("PDF upload, duplicate and two index passes OK", flush=True)
    history = []
    for query, expected in [
        ("Which port does Project Orion use according to orion.pdf?", "9132"),
        ("Who owns its release?", "Mira Sol"),
    ]:
        result = request("POST", "/ask", json={"query": query, "chat_history": history})
        print(
            result["mode"],
            result["standalone_query"],
            [c["label"] for c in result["citations"]],
            flush=True,
        )
        assert result["mode"] == "RAG + Agent" and not result["retrieval_error"]
        assert expected.casefold() in result["answer"].casefold(), result["answer"]
        assert "orion.pdf, p.2" in [c["label"] for c in result["citations"]]
        assert "[orion.pdf, p.2]" in result["answer"]
        if history:
            assert "orion" in result["standalone_query"].casefold()
        history.extend(
            [
                {"role": "user", "content": query},
                {"role": "assistant", "content": result["answer"], "mode": result["mode"]},
            ]
        )
    direct = request(
        "POST", "/ask", json={"query": "Give the time complexity of binary search on a sorted array."}
    )
    assert direct["mode"] == "Direct GenAI" and direct["answer"] and not direct["citations"]
    assert request("DELETE", "/documents/orion.pdf")["removed_chunks"] == 2
    assert request("GET", "/documents")["pdf_count"] == 0
    assert request("DELETE", "/index")["chunks_remaining"] == 0
    print("Direct chat, document deletion and clear OK", flush=True)


def main():
    if not __debug__:
        raise RuntimeError("Run without Python optimization to enable assertions.")
    with (
        tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp,
        patch.object(rag, "DATA_PATH", Path(tmp) / "data"),
        patch.object(rag, "CHROMA_PATH", Path(tmp) / "chroma"),
        socket.socket() as sock,
    ):
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started, "Uvicorn did not start"
            with httpx.Client(
                base_url=f"http://127.0.0.1:{sock.getsockname()[1]}", timeout=120, trust_env=False
            ) as client:
                exercise(client)
        finally:
            server.should_exit = True
            thread.join(timeout=10)


if __name__ == "__main__":
    main()
