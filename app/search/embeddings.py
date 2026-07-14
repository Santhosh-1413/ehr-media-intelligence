"""Sentence-transformer embeddings (all-MiniLM-L6-v2) with lazy loading.

An *embedder* is any callable ``list[str] -> list[list[float]]``. The real one
wraps a cached SentenceTransformer; tests can inject a lightweight fake so they
never download the model or import torch.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Callable, List

from app import config

Embedder = Callable[[List[str]], List[List[float]]]


@lru_cache(maxsize=2)
def _load_model(model_name: str):
    # Imported lazily so importing this module doesn't pull in torch.
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(model_name)


def get_embedder(model_name: str | None = None) -> Embedder:
    """Return an embedder backed by the configured sentence-transformer model."""
    name = model_name or config.EMBED_MODEL

    def embed(texts: List[str]) -> List[List[float]]:
        model = _load_model(name)
        vecs = model.encode(list(texts), normalize_embeddings=True, convert_to_numpy=True)
        return [v.tolist() for v in vecs]

    return embed
