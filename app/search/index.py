"""ChromaDB-backed vector index over record text + AI summaries (Task 4).

Embeddings are computed by an injected *embedder* and passed to Chroma directly
(we don't rely on Chroma's own embedding function), which keeps the model choice
in one place and lets tests use a fake embedder. Cosine distance is used so a
relevance score of ``1 - distance`` lands in a familiar 0..1 range.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

from app import config
from app.models import CanonicalPatient, PatientSummary
from app.search.embeddings import Embedder

COLLECTION = "ehr_records"
RESOURCE_TYPES = ("DocumentReference", "DiagnosticReport", "Summary")


def _snippet(text: str, n: int = 240) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n].rstrip() + "…"


def _date_ord(d: Optional[date]) -> int:
    return d.toordinal() if d else 0


class EhrIndex:
    def __init__(self, embedder: Embedder, path: str | None = None, name: str = COLLECTION):
        import chromadb

        if path is None:
            self._client = chromadb.EphemeralClient()
        else:
            self._client = chromadb.PersistentClient(path=str(path))
        self.embedder = embedder
        self.name = name
        self.collection = self._client.get_or_create_collection(
            name=name, metadata={"hnsw:space": "cosine"}
        )

    # -- writing -------------------------------------------------------------

    def reset(self) -> None:
        try:
            self._client.delete_collection(self.name)
        except Exception:
            pass
        self.collection = self._client.get_or_create_collection(
            name=self.name, metadata={"hnsw:space": "cosine"}
        )

    def add_patient(self, patient: CanonicalPatient, summary: Optional[PatientSummary] = None) -> int:
        ids: list[str] = []
        texts: list[str] = []
        metas: list[dict[str, Any]] = []
        summary_snip = _snippet(summary.narrative, 200) if summary else ""

        def _base_meta(title: str, rtype: str, d: Optional[date], subtype: str, kind: str) -> dict:
            return {
                "patient_id": patient.patient_id,
                "patient_name": patient.full_name,
                "mrn": patient.mrn,
                "resource_type": rtype,
                "subtype": subtype,
                "kind": kind,
                "title": title,
                "date": d.isoformat() if d else "",
                "date_ord": _date_ord(d),
                "summary_snippet": summary_snip,
            }

        for rec in patient.records:
            rtype = "DiagnosticReport" if rec.kind == "diagnostic" else "DocumentReference"
            ids.append(f"{patient.patient_id}:{rec.record_id}")
            texts.append(rec.searchable_text)
            meta = _base_meta(rec.title, rtype, rec.date, rec.subtype, rec.kind)
            meta["snippet"] = _snippet(rec.searchable_text)
            metas.append(meta)

        if summary is not None:
            latest = max((r.date for r in patient.records if r.date), default=None)
            ids.append(f"{patient.patient_id}:summary")
            texts.append(summary.narrative)
            meta = _base_meta("AI Clinical Summary", "Summary", latest, "summary", "summary")
            meta["snippet"] = _snippet(summary.narrative)
            metas.append(meta)

        if ids:
            self.collection.add(ids=ids, embeddings=self.embedder(texts), documents=texts, metadatas=metas)
        return len(ids)

    def count(self) -> int:
        return self.collection.count()

    # -- reading -------------------------------------------------------------

    @staticmethod
    def _build_where(
        resource_type: Optional[str], date_from: Optional[date], date_to: Optional[date]
    ) -> Optional[dict[str, Any]]:
        conds: list[dict[str, Any]] = []
        if resource_type:
            conds.append({"resource_type": {"$eq": resource_type}})
        if date_from:
            conds.append({"date_ord": {"$gte": date_from.toordinal()}})
        if date_to:
            conds.append({"date_ord": {"$lte": date_to.toordinal()}})
        if not conds:
            return None
        return conds[0] if len(conds) == 1 else {"$and": conds}

    def search(
        self,
        query_text: str,
        top_k: int = config.SEARCH_TOP_K,
        resource_type: Optional[str] = None,
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
    ) -> list[dict[str, Any]]:
        where = self._build_where(resource_type, date_from, date_to)
        result = self.collection.query(
            query_embeddings=self.embedder([query_text]),
            n_results=max(1, top_k),
            where=where,
        )
        out: list[dict[str, Any]] = []
        ids = result.get("ids", [[]])[0]
        distances = result.get("distances", [[]])[0]
        metadatas = result.get("metadatas", [[]])[0]
        documents = result.get("documents", [[]])[0]
        for i, _id in enumerate(ids):
            distance = float(distances[i])
            out.append(
                {
                    "id": _id,
                    "score": round(max(0.0, 1.0 - distance), 4),
                    "distance": round(distance, 4),
                    "metadata": metadatas[i],
                    "document": documents[i],
                }
            )
        return out
