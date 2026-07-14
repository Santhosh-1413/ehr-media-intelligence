"""Central configuration, driven by environment variables with safe defaults."""

from __future__ import annotations

import os
from pathlib import Path

# Repo root = two levels up from this file (app/config.py -> app -> root).
ROOT = Path(__file__).resolve().parent.parent

# --- Data / storage locations ----------------------------------------------
DATA_DIR = ROOT / "data"
SAMPLE_DIR = DATA_DIR / "sample"
STORE_DIR = Path(os.getenv("EHR_STORE_DIR", str(DATA_DIR / "store")))

BUNDLE_DB = STORE_DIR / "bundles.sqlite"        # Task 2: FHIR bundle store
SUMMARY_CACHE_DB = STORE_DIR / "summaries.sqlite"  # Task 3: summary cache
CHROMA_DIR = STORE_DIR / "chroma"               # Task 4: vector store

# --- LLM (Task 3) -----------------------------------------------------------
def _flag(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


USE_LLM = _flag("EHR_USE_LLM", True)
LLM_MODEL = os.getenv("EHR_LLM_MODEL", "claude-haiku-4-5-20251001")
SUMMARY_WORD_LIMIT = 200

# --- Embeddings / search (Task 4) -------------------------------------------
EMBED_MODEL = os.getenv("EHR_EMBED_MODEL", "all-MiniLM-L6-v2")
SEARCH_TOP_K = 5

DISCLAIMER = (
    "AI-generated summary. Not a clinical decision and not a substitute for review "
    "of the source record by a qualified clinician."
)


def ensure_store() -> Path:
    """Create the store directory if needed and return it."""
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    return STORE_DIR
