"""End-to-end pipeline: ingest -> FHIR -> summarize -> index.

Usage:
    python scripts/build_pipeline.py [--no-llm] [--rebuild]

Outputs (under data/store/):
    bundles.sqlite       FHIR bundles (SQLite store)
    summaries.sqlite     cached AI summaries
    chroma/              vector index
    bundles/*.json       one FHIR Bundle JSON per patient (inspectable)
    audit_log.json       per-patient cleaning audit
    validation_report.txt / .json
"""

from __future__ import annotations

import argparse
import json
import sys

from app import config
from app.fhir import validation
from app.fhir.bundle import build_bundle_dict
from app.fhir.store import BundleStore
from app.ingestion import pipeline
from app.search.embeddings import get_embedder
from app.search.index import EhrIndex
from app.summarize.cache import SummaryCache
from app.summarize.summarizer import summarize_patient


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the EHR intelligence pipeline.")
    parser.add_argument("--no-llm", action="store_true", help="Force the deterministic summarizer.")
    parser.add_argument("--rebuild", action="store_true", help="Reset the vector index first.")
    args = parser.parse_args(argv)

    use_llm = config.USE_LLM and not args.no_llm
    store_dir = config.ensure_store()
    bundles_json_dir = store_dir / "bundles"
    bundles_json_dir.mkdir(exist_ok=True)

    print("== Task 1: Ingestion & cleaning ==")
    patients, audits = pipeline.ingest_samples()
    total_records = sum(len(p.records) for p in patients)
    total_changes = sum(len(a) for a in audits)
    print(f"  {len(patients)} patients, {total_records} records, {total_changes} audited changes")
    (store_dir / "audit_log.json").write_text(
        json.dumps([a.model_dump() for a in audits], indent=2, default=str), encoding="utf-8"
    )

    print("== Task 2: FHIR R4B normalization ==")
    store = BundleStore()
    bundles: dict[str, dict] = {}
    for p in patients:
        bundle = build_bundle_dict(p)
        bundles[p.patient_id] = bundle
        store.save(
            p.patient_id, p.mrn, p.full_name,
            p.birth_date.isoformat() if p.birth_date else None, p.gender, bundle,
        )
        (bundles_json_dir / f"{p.patient_id}.json").write_text(
            json.dumps(bundle, indent=2), encoding="utf-8"
        )
    report = validation.validate_bundles(bundles)
    (store_dir / "validation_report.txt").write_text(validation.format_report(report), encoding="utf-8")
    (store_dir / "validation_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"  {report['valid_bundles']}/{report['bundle_count']} bundles valid, "
          f"{report['total_errors']} errors")

    print(f"== Task 3: AI summarization (LLM={'on' if use_llm else 'off (fallback)'}) ==")
    cache = SummaryCache()
    summaries = {}
    for p in patients:
        summary = summarize_patient(p, cache=cache, use_llm=use_llm)
        summaries[p.patient_id] = summary
        print(f"  {p.mrn} {p.full_name}: {summary.word_count} words [{summary.generated_by}]")
    (store_dir / "summaries.json").write_text(
        json.dumps([s.model_dump() for s in summaries.values()], indent=2), encoding="utf-8"
    )

    print("== Task 4: Semantic index ==")
    embedder = get_embedder()
    index = EhrIndex(embedder, path=str(config.CHROMA_DIR))
    if args.rebuild:
        index.reset()
    indexed = 0
    for p in patients:
        indexed += index.add_patient(p, summaries[p.patient_id])
    print(f"  indexed {indexed} items into ChromaDB ({index.count()} total)")

    store.close()
    cache.close()
    print("\nDone. Start the API with:  uvicorn app.api.main:app --reload")
    return 0


if __name__ == "__main__":
    sys.exit(main())
