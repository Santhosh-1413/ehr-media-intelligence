"""Request/response models for the search API."""

from __future__ import annotations

from datetime import date
from typing import Optional

from pydantic import BaseModel, Field

from app.search.index import RESOURCE_TYPES


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, description="Free-text clinical query")
    top_k: int = Field(5, ge=1, le=50)
    resource_type: Optional[str] = Field(None, description=f"One of {RESOURCE_TYPES}")
    date_from: Optional[date] = None
    date_to: Optional[date] = None


class SearchResultItem(BaseModel):
    id: str
    score: float
    patient_id: Optional[str] = None
    patient_name: Optional[str] = None
    mrn: Optional[str] = None
    resource_type: Optional[str] = None
    subtype: Optional[str] = None
    title: Optional[str] = None
    date: Optional[str] = None
    snippet: str = ""
    summary_snippet: str = ""


class SearchResponse(BaseModel):
    query: str
    count: int
    took_ms: float
    results: list[SearchResultItem]


class PatientListItem(BaseModel):
    patient_id: str
    mrn: str
    name: Optional[str] = None
    birth_date: Optional[str] = None
    gender: Optional[str] = None
    record_count: int = 0


class HealthResponse(BaseModel):
    status: str
    patients: int
    indexed_items: int
