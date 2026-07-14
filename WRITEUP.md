# EHR Media Intelligence Platform — Write-up

## Overview
A five-stage pipeline — **ingest → clean → FHIR-normalize → AI-summarize → semantic search** —
fronted by a clinician search UI. A provider-neutral Pydantic **canonical model** sits between
the messy inputs and the FHIR output so cleaning rules and FHIR mapping evolve independently,
and every transformation is captured in a per-patient **audit log**.

## Key design decisions
- **Canonical intermediate representation.** Loaders flatten JSON/CSV/text into one loose raw
  shape; cleaning produces validated `CanonicalPatient` models. This keeps parsing, cleaning,
  and FHIR mapping decoupled and independently testable.
- **Deterministic identity resolution.** MRNs are canonicalized (strip `MRN`/separators,
  zero-pad) so `456`, `MRN-000456`, and `000456` collapse. A union-find merges records that
  share family-name + DOB under different MRNs. DOB conflicts under one MRN are resolved by
  majority vote. Every decision is logged.
- **FHIR R4B via `fhir.resources`.** The library's latest release defaults to R5; R4 lives
  under the `R4B` sub-package (R4B is the R4-family maintenance release). Bundles are
  `collection` type with relative references matching each entry's `fullUrl`, so `subject`
  and `encounter` links resolve. I added `Observation` (a 4th resource type) so lab values
  carry FHIR-native interpretation flags and `DiagnosticReport.result` references resolve.
- **Grounded summaries.** The four required structured fields are extracted **deterministically**
  from the records; the LLM only writes the prose narrative from those facts. This bounds
  hallucination on the clinically load-bearing content while still giving a fluent summary.
- **LLM via Claude Agent SDK, with a hard fallback.** One-shot, tools disabled, Haiku model.
  Any failure (no CLI/auth/network) transparently falls back to a deterministic template, and
  `EHR_USE_LLM=0` forces it — so the pipeline, tests, and demo always run offline.
- **Caching.** Summaries are cached in SQLite keyed by `patient_id + sha256(record content)`;
  re-runs on unchanged data skip the LLM entirely.
- **Search.** `all-MiniLM-L6-v2` embeddings in ChromaDB with cosine distance; relevance =
  `1 − distance`. Resource-type and date-range filters use Chroma metadata (`date_ord` as an
  ordinal integer). For ~50 records this returns well under the 2-second target.

## Tradeoffs
- **Structured extraction is rule-based**, not model-driven — reproducible and safe, but the
  diagnosis keyword list is finite. With more time I'd use the LLM to *propose* structured
  fields and validate them against the source text (grounding check) rather than hard-coding.
- **R4B instead of strict R4.** R4B is the practical, library-supported R4 target; a pure-R4
  profile validator (e.g. HAPI) wasn't in scope.
- **Chroma metadata filtering** keeps everything in one store, at the cost of storing a derived
  `date_ord`. Records with no parseable date sort last and are excluded from date-bounded queries.
- **Tailwind via CDN** keeps the frontend build-free (no Node), trading a runtime CDN dependency
  for zero setup.

## What I'd improve with more time
- LLM-assisted structured extraction with automatic source-grounding verification.
- Real FHIR profile validation (terminology bindings, cardinality) via a HAPI validator.
- Incremental indexing + a larger, generated synthetic dataset to benchmark the 50-record SLA.
- Auth, pagination, result highlighting, and a proper React component tree for the UI.

## FHIR / clinical concepts I researched
- R4 vs **R4B** packaging in `fhir.resources`, and required elements per resource
  (`Encounter.status/class`, `DocumentReference.status/content`, `DiagnosticReport.status/code`,
  `Observation.status/code`).
- Bundle reference resolution (`fullUrl` ↔ relative references) for `collection` bundles.
- `v3-ObservationInterpretation` codes (H/L/A) for flagging abnormal labs, and using
  `DiagnosticReport.result → Observation` for structured lab panels.

## How I validated AI summary quality
- **Structural checks (tests):** every summary is <200 words, contains the four required
  sections, and always carries the AI-generated disclaimer.
- **Grounding:** structured fields are derived only from the source records; the narrative
  prompt forbids invented facts and is fed only extracted context.
- **Determinism:** the fallback is fully reproducible, giving a stable baseline to diff LLM
  output against. Caching guarantees identical inputs → identical stored summaries.
- **Spot-checks:** sample patients cover cardiology (NSTEMI/PCI + abnormal lipids), diabetes
  (retinopathy + high A1c), pneumonia (incidental nodule flagged), UTI, and oncology — each
  summary was reviewed for faithful chief-concern, diagnosis, media, and anomaly coverage.
