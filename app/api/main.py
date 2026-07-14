"""FastAPI app: semantic search endpoint (Task 4) + serves the UI (Task 5)."""

from __future__ import annotations

import time
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import config
from app.api.schemas import (
    HealthResponse,
    PatientListItem,
    SearchRequest,
    SearchResponse,
)
from app.search.index import RESOURCE_TYPES
from app.search.query import SearchService

FRONTEND_DIR = config.ROOT / "frontend"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Warm the embedding model at startup so the first real query meets the <2s SLA.
    try:
        get_service().embedder(["warmup"])
    except Exception:
        pass
    yield


app = FastAPI(
    title="EHR Media Intelligence Platform",
    description="Ingest, FHIR-normalize, AI-summarize, and semantically search EHR media records.",
    version="0.1.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
)

# --- lazy, overridable service ---------------------------------------------
_service: Optional[SearchService] = None


def get_service() -> SearchService:
    global _service
    if _service is None:
        _service = SearchService()
    return _service


# --- API --------------------------------------------------------------------


@app.get("/health", response_model=HealthResponse)
def health(svc: SearchService = Depends(get_service)) -> HealthResponse:
    return HealthResponse(
        status="ok",
        patients=len(svc.list_patients()),
        indexed_items=svc.index.count(),
    )


@app.get("/patients", response_model=list[PatientListItem])
def patients(svc: SearchService = Depends(get_service)) -> list[PatientListItem]:
    return [PatientListItem(**p) for p in svc.list_patients()]


@app.post("/search", response_model=SearchResponse)
def search(req: SearchRequest, svc: SearchService = Depends(get_service)) -> SearchResponse:
    if req.resource_type and req.resource_type not in RESOURCE_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"resource_type must be one of {list(RESOURCE_TYPES)}",
        )
    if req.date_from and req.date_to and req.date_from > req.date_to:
        raise HTTPException(status_code=400, detail="date_from must be <= date_to")

    start = time.perf_counter()
    results = svc.search(
        req.query,
        top_k=req.top_k,
        resource_type=req.resource_type,
        date_from=req.date_from,
        date_to=req.date_to,
    )
    took_ms = round((time.perf_counter() - start) * 1000, 2)
    return SearchResponse(query=req.query, count=len(results), took_ms=took_ms, results=results)


@app.get("/patient/{patient_id}")
def patient_detail(patient_id: str, svc: SearchService = Depends(get_service)) -> JSONResponse:
    detail = svc.patient_detail(patient_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Unknown patient '{patient_id}'")
    return JSONResponse(detail)


# --- frontend (Task 5) ------------------------------------------------------


@app.get("/")
def index() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")
