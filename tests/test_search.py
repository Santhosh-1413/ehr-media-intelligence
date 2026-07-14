"""Task 4 tests — vector index, filters, and the /search API (offline, fake embedder)."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.api import main as api_main
from app.fhir.bundle import build_bundle_dict
from app.fhir.store import BundleStore
from app.search.index import EhrIndex
from app.search.query import SearchService
from app.summarize.cache import SummaryCache
from app.summarize.summarizer import summarize_patient


@pytest.fixture
def built_index(fake_embedder, sample_patients):
    index = EhrIndex(fake_embedder, path=None)  # in-memory
    summaries = {p.patient_id: summarize_patient(p, use_llm=False) for p in sample_patients}
    total = sum(index.add_patient(p, summaries[p.patient_id]) for p in sample_patients)
    return index, summaries, total


def test_index_counts_records_plus_summaries(built_index, sample_patients):
    index, _, total = built_index
    expected = sum(len(p.records) for p in sample_patients) + len(sample_patients)
    assert total == expected
    assert index.count() == expected


def test_exact_text_query_ranks_its_record_first(built_index, sample_patients):
    index, _, _ = built_index
    john = next(p for p in sample_patients if p.mrn == "000123")
    rec = john.records[0]
    hits = index.search(rec.searchable_text, top_k=5)
    assert hits[0]["id"] == f"{john.patient_id}:{rec.record_id}"
    assert hits[0]["score"] >= 0.99  # identical text -> ~zero cosine distance


def test_scores_within_unit_range(built_index):
    index, _, _ = built_index
    for hit in index.search("chest pain and cardiac evaluation", top_k=5):
        assert 0.0 <= hit["score"] <= 1.0


def test_resource_type_filter(built_index):
    index, _, _ = built_index
    hits = index.search("panel", top_k=10, resource_type="DiagnosticReport")
    assert hits and all(h["metadata"]["resource_type"] == "DiagnosticReport" for h in hits)


def test_date_range_filter(built_index):
    index, _, _ = built_index
    hits = index.search("summary", top_k=20, date_from=date(2024, 5, 1), date_to=date(2024, 12, 31))
    for h in hits:
        assert h["metadata"]["date_ord"] >= date(2024, 5, 1).toordinal()
        assert h["metadata"]["date_ord"] <= date(2024, 12, 31).toordinal()


# --- API layer --------------------------------------------------------------


@pytest.fixture
def client(tmp_path, fake_embedder, sample_patients):
    index = EhrIndex(fake_embedder, path=None)
    bundles = BundleStore(tmp_path / "bundles.sqlite")
    cache = SummaryCache(tmp_path / "summaries.sqlite")
    for p in sample_patients:
        summary = summarize_patient(p, cache=cache, use_llm=False)
        bundles.save(p.patient_id, p.mrn, p.full_name,
                     p.birth_date.isoformat() if p.birth_date else None, p.gender,
                     build_bundle_dict(p))
        index.add_patient(p, summary)
    svc = SearchService(embedder=fake_embedder, index=index, bundles=bundles, cache=cache)

    api_main.app.dependency_overrides[api_main.get_service] = lambda: svc
    yield TestClient(api_main.app)
    api_main.app.dependency_overrides.clear()


def test_health_endpoint(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["patients"] > 0 and body["indexed_items"] > 0


def test_search_endpoint_returns_ranked_results(client):
    r = client.post("/search", json={"query": "pneumonia and lung nodule", "top_k": 5})
    assert r.status_code == 200
    body = r.json()
    assert body["count"] <= 5
    assert len(body["results"]) == body["count"]
    if body["results"]:
        scores = [x["score"] for x in body["results"]]
        assert scores == sorted(scores, reverse=True)


def test_search_rejects_bad_resource_type(client):
    r = client.post("/search", json={"query": "x", "resource_type": "Nope"})
    assert r.status_code == 400


def test_patient_detail_endpoint(client, sample_patients):
    pid = sample_patients[0].patient_id
    r = client.get(f"/patient/{pid}")
    assert r.status_code == 200
    body = r.json()
    assert body["patient"]["patient_id"] == pid
    assert body["summary"] is not None
    assert len(body["resources"]) >= 2


def test_patient_detail_404(client):
    assert client.get("/patient/does-not-exist").status_code == 404
