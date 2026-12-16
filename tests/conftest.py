# pytest runs this file before any test.
# It forces mock mode, so tests never call a real API, even if .env says
# MOCK_MODE=false. It must be set before app/config.py is imported.

import os
from pathlib import Path

from dotenv import dotenv_values

os.environ["MOCK_MODE"] = "true"
os.environ["MOCK_ATTRACTIONS"] = "false"
# Without this, fake replies from the tests could be saved in the real LLM cache.
os.environ["LLM_CACHE"] = "false"
os.environ["LLM_REPLAY"] = "off"
# Tests must not read saved answers of real services, and never send a trace to Langfuse.
os.environ["TOOL_CACHE"] = "false"
os.environ["TRACING"] = "false"
# No database either: a normal test must work without Docker and never touch saved trips.
# Tests marked "postgres" use the address from .env, which is read here first.
REAL_DATABASE_URL = os.getenv("DATABASE_URL") or dotenv_values(Path(__file__).parent.parent / ".env").get("DATABASE_URL", "")
os.environ["DATABASE_URL"] = ""
# Without a key, a test that forgets the fake LLM fails instead of using a real request.
os.environ["LLM_API_KEY"] = ""

import hashlib
import tempfile

import numpy as np
import pytest

from mcp_servers import retrieval


def fake_embed(texts):
    """Counts words, so texts that share words get similar vectors. It knows nothing about meaning."""
    vectors = np.zeros((len(texts), 384))
    vectors[:, 0] = 0.1  # So that a text is never only zeros.
    for row, text in enumerate(texts):
        for word in retrieval.words(text):
            vectors[row, 1 + int(hashlib.md5(word.encode()).hexdigest(), 16) % 383] += 1
    return vectors


@pytest.fixture(autouse=True)
def no_real_embedding_model(monkeypatch, request):
    # The real model is a 90 MB download. Only tests marked "network" or "postgres" may use it.
    # The index goes to a temporary folder, so fake vectors never replace the real ones.
    with tempfile.TemporaryDirectory() as folder:
        monkeypatch.setattr(retrieval, "INDEX_FILE", Path(folder) / "reviews.npz")
        if "network" not in request.keywords and "postgres" not in request.keywords:
            monkeypatch.setattr(retrieval, "embed", fake_embed)
        yield
