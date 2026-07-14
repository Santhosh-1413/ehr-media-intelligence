"""Application-level search service wiring the vector index to the data stores.

Used by the FastAPI layer so the API stays thin. Opens the persistent Chroma
index, the FHIR bundle store, and the summary cache, and returns enriched,
UI-ready results.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

from app import config
from app.fhir.store import BundleStore
from app.search.embeddings import get_embedder
from app.search.index import EhrIndex
from app.summarize.cache import SummaryCache


class SearchService:
    def __init__(
        self,
        embedder=None,
        index: Optional[EhrIndex] = None,
        bundles: Optional[BundleStore] = None,
        cache: Optional[SummaryCache] = None,
    ) -> None:
        self.embedder = embedder or get_embedder()
        self.index = index or EhrIndex(self.embedder, path=str(config.CHROMA_DIR))
        self.bundles = bundles or BundleStore()
        self.cache = cache or SummaryCache()

    def search(
        self,
        query_text: str,
        top_k: int = config.SEARCH_TOP_K,
        resource_type: Optional[str] = None,
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
    ) -> list[dict[str, Any]]:
        hits = self.index.search(
            query_text, top_k=top_k, resource_type=resource_type,
            date_from=date_from, date_to=date_to,
        )
        results = []
        for h in hits:
            m = h["metadata"]
            results.append(
                {
                    "id": h["id"],
                    "score": h["score"],
                    "patient_id": m.get("patient_id"),
                    "patient_name": m.get("patient_name"),
                    "mrn": m.get("mrn"),
                    "resource_type": m.get("resource_type"),
                    "subtype": m.get("subtype"),
                    "title": m.get("title"),
                    "date": m.get("date") or None,
                    "snippet": m.get("snippet", ""),
                    "summary_snippet": m.get("summary_snippet", ""),
                }
            )
        return results

    def list_patients(self) -> list[dict[str, Any]]:
        return self.bundles.list_patients()

    def patient_detail(self, patient_id: str) -> Optional[dict[str, Any]]:
        meta = self.bundles.get_meta(patient_id)
        bundle = self.bundles.get(patient_id)
        if meta is None or bundle is None:
            return None
        summary = next(
            (s for s in self.cache.all_summaries() if s.patient_id == patient_id), None
        )
        resources = [
            {
                "resource_type": e["resource"]["resourceType"],
                "id": e["resource"].get("id"),
                "title": _resource_title(e["resource"]),
                "date": _resource_date(e["resource"]),
            }
            for e in bundle.get("entry", [])
        ]
        return {
            "patient": meta,
            "summary": summary.model_dump() if summary else None,
            "resources": resources,
            "bundle": bundle,
        }


def _resource_title(res: dict) -> str:
    for path in (("description",), ("code", "text"), ("type", "text")):
        cur: Any = res
        for key in path:
            cur = cur.get(key) if isinstance(cur, dict) else None
        if isinstance(cur, str) and cur:
            return cur
    if res.get("resourceType") == "Patient":
        names = res.get("name") or [{}]
        return names[0].get("text", "Patient")
    return res.get("resourceType", "Resource")


def _resource_date(res: dict) -> Optional[str]:
    return res.get("date") or res.get("effectiveDateTime") or res.get("birthDate")
