"""Shared pytest fixtures.

All tests run fully offline:
* ``EHR_USE_LLM=0`` forces the deterministic summarizer (no CLI/network).
* A deterministic *fake* embedder avoids downloading the sentence-transformer model.
"""

from __future__ import annotations

import hashlib
import os

os.environ.setdefault("EHR_USE_LLM", "0")

import pytest  # noqa: E402

from app import config  # noqa: E402
from app.ingestion import pipeline  # noqa: E402


@pytest.fixture(autouse=True)
def _force_fallback_llm(monkeypatch):
    """Never call the real LLM during tests."""
    monkeypatch.setattr(config, "USE_LLM", False, raising=False)


@pytest.fixture
def sample_patients():
    """The cleaned canonical patients from the bundled sample data."""
    patients, _ = pipeline.ingest_samples()
    return patients


@pytest.fixture
def sample_ingest():
    """(patients, audits) from the bundled sample data."""
    return pipeline.ingest_samples()


@pytest.fixture
def fake_embedder():
    """Deterministic embedding: hash text into a small fixed-length vector.

    Good enough for exact/near-duplicate matching in tests without loading torch.
    """
    dim = 32

    def embed(texts: list[str]) -> list[list[float]]:
        vecs = []
        for t in texts:
            h = hashlib.sha256((t or "").lower().encode()).digest()
            vec = [((h[i % len(h)] / 255.0) * 2.0 - 1.0) for i in range(dim)]
            vecs.append(vec)
        return vecs

    return embed
