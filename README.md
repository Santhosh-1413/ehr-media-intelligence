# EHR Media Intelligence Platform

An AI-powered pipeline that ingests messy, heterogeneous EHR media records, cleans and
normalizes them, maps them to **HL7 FHIR R4 (R4B)**, generates **AI clinical summaries**,
and exposes a **semantic search** API with a clinician-facing web UI.

Built for the NYCEDC / Onye AI Full-stack Internship assessment.

> ⚠️ All data in this repo is **synthetic**. No real patient information is included.

---

## What it does (by task)

| Task | Module | Summary |
|------|--------|---------|
| 1. Ingestion & cleaning | `app/ingestion/` | Loads JSON + CSV + plain-text; normalizes dates/gender/MRNs; dedupes; resolves conflicting identifiers; emits validated Pydantic models + a per-patient **audit log**. |
| 2. FHIR R4B normalization | `app/fhir/` | Maps to `Patient`, `Encounter`, `DocumentReference`, `DiagnosticReport`, `Observation`; builds a per-patient **Bundle** with correct `subject`/`encounter` references; validates via `fhir.resources` and stores in **SQLite**. |
| 3. AI summarization | `app/summarize/` | Generates a <200-word clinical summary (chief concern, key diagnoses, recent media, flagged anomalies) via the **Claude Agent SDK**, with an offline deterministic fallback and a **SQLite cache** keyed by patient + record hash. |
| 4. Semantic search | `app/search/`, `app/api/` | Embeds record text + AI summaries with **`all-MiniLM-L6-v2`**, stores vectors in **ChromaDB**, and serves `POST /search` (top-5, relevance scores, resource-type + date filters). |
| 5. Frontend UI | `frontend/` | Tailwind + vanilla JS: search bar, ranked result cards (name/MRN, date, type badge, score, snippet), patient detail drawer, filters, loading/empty states, ARIA + keyboard nav. |

## Architecture

```
raw JSON/CSV/TXT
      │  app/ingestion (load → clean → audit)
      ▼
CanonicalPatient (Pydantic)  ──►  app/fhir (map → Bundle → validate → SQLite)
      │                                   │
      │                                   ▼
      │                            FHIR Bundles (bundles.sqlite + bundles/*.json)
      ▼
app/summarize (LLM/fallback → cache)  ──►  summaries.sqlite
      │
      ▼
app/search (MiniLM embeddings → ChromaDB)  ──►  chroma/
      │
      ▼
app/api (FastAPI /search, /patient, /health)  ──►  frontend/ (Tailwind UI)
```

## Requirements

- **Python 3.11+** (developed & verified on 3.14)
- The **Claude Code CLI** (for real LLM summaries — optional; a fallback runs without it)
- Internet on first run (to download Python wheels + the MiniLM model, ~90 MB)

Core stack: FastAPI · Pydantic v2 · fhir.resources (R4B) · sentence-transformers · ChromaDB ·
SQLite · claude-agent-sdk · pytest.

## Setup

```bash
# 1. Create a virtual environment (Python 3.11+)
python -m venv .venv
#   Windows:   py -3.14 -m venv .venv
#   activate:  source .venv/bin/activate   |   .venv\Scripts\activate

# 2. Install
pip install -r requirements.txt
pip install -e . --no-deps           # make the `app` package importable
```

> **Windows long-path note:** `torch` extracts very deeply-nested files. If Windows long
> paths are disabled (the default) **and** your project sits under a long directory (e.g.
> OneDrive), pip can fail with `WinError 206: filename or extension is too long`. Fix by
> either (a) creating the venv at a short path outside the project, e.g.
> `py -3.14 -m venv C:\ehrvenv` then `C:\ehrvenv\Scripts\pip install -r requirements.txt`,
> or (b) enabling long paths (admin): set `HKLM\SYSTEM\CurrentControlSet\Control\FileSystem\LongPathsEnabled = 1`.

## Run the pipeline

```bash
python scripts/build_pipeline.py            # ingest → FHIR → summarize → index
python scripts/build_pipeline.py --no-llm   # force the deterministic summarizer
python scripts/build_pipeline.py --rebuild  # reset the vector index first
```

Artifacts land in `data/store/`: `bundles.sqlite`, `summaries.sqlite`, `chroma/`,
`bundles/*.json`, `audit_log.json`, `validation_report.txt`.

## Run the API + UI

```bash
uvicorn app.api.main:app --reload
# open http://127.0.0.1:8000  (interactive API docs at /docs)
```

Try queries like *"chest pain after cardiac stent"*, *"abnormal glucose"*, or
*"incidental lung nodule follow-up"*, and filter by resource type / date.

## Tests

```bash
pytest            # fully offline: forces the fallback summarizer + a fake embedder
```

Coverage includes 6+ cleaning edge cases, FHIR validity + reference resolution, summary
constraints + caching, and the search filters + API endpoints.

## LLM authentication (Task 3)

The Claude Agent SDK spawns the installed **Claude Code CLI**, which uses your existing
Claude Code login — so **no API key is normally required**. If the SDK reports it needs an
explicit credential, do a one-time `claude setup-token` and set `CLAUDE_CODE_OAUTH_TOKEN`
(or set `ANTHROPIC_API_KEY`). Set `EHR_USE_LLM=0` to always use the offline fallback.

## Configuration

Environment variables (see `.env.example`): `EHR_USE_LLM`, `EHR_LLM_MODEL`,
`EHR_EMBED_MODEL`, `EHR_STORE_DIR`.

## Project layout

```
app/           ingestion · fhir · summarize · search · api
frontend/      index.html + app.js (Tailwind CDN, Fetch API)
scripts/       build_pipeline.py
data/sample/   synthetic JSON / CSV / text inputs
tests/         pytest suite (offline)
```

See `WRITEUP.md` for design decisions, tradeoffs, and how AI summary quality was validated.
