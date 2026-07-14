"""Loaders that turn heterogeneous input files into a common *raw record* dict.

Each loader emits dicts with the same keys so the cleaning stage does not need to
know which file a record came from. The raw shape is intentionally loose (all
strings, missing keys allowed) — cleaning is responsible for validation.

Raw record keys:
    source_format : "json" | "csv" | "text"
    record_id     : source-scoped identifier (best-effort)
    mrn, patient_name, dob, sex : raw demographic strings
    kind          : "document" | "diagnostic"
    subtype, title, date, text  : raw content strings
    observations  : list[{name, value, unit, flag}]  (diagnostic only)
    conclusion    : str | None
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any


def _raw(**kwargs: Any) -> dict[str, Any]:
    base = {
        "source_format": "",
        "record_id": "",
        "mrn": "",
        "patient_name": "",
        "dob": "",
        "sex": "",
        "kind": "document",
        "subtype": "",
        "title": "",
        "date": "",
        "text": "",
        "observations": [],
        "conclusion": None,
    }
    base.update(kwargs)
    return base


def load_json(path: str | Path) -> list[dict[str, Any]]:
    """Load a JSON EHR export (a dict with a ``records`` list, or a bare list)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    records = data.get("records", []) if isinstance(data, dict) else data
    out: list[dict[str, Any]] = []
    for i, r in enumerate(records):
        out.append(
            _raw(
                source_format="json",
                record_id=f"json-{i}",
                mrn=str(r.get("mrn", "")),
                patient_name=str(r.get("patient_name", "")),
                dob=str(r.get("dob", "") or ""),
                sex=str(r.get("sex", "") or ""),
                kind="document",
                subtype=str(r.get("document_type", "note")),
                title=str(r.get("title", "")),
                date=str(r.get("document_date", "") or ""),
                text=str(r.get("body", "")),
            )
        )
    return out


def load_csv(path: str | Path) -> list[dict[str, Any]]:
    """Load a CSV of lab observations, grouping rows into diagnostic reports.

    One CSV row = one observation. Rows are grouped into a single report by
    (mrn, panel, collected date) so a Lipid Panel with four analytes becomes one
    DiagnosticReport with four observations.
    """
    groups: dict[tuple[str, str, str], dict[str, Any]] = {}
    order: list[tuple[str, str, str]] = []

    with Path(path).open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            mrn = (row.get("mrn") or "").strip()
            panel = (row.get("panel") or "Lab Panel").strip()
            collected = (row.get("collected") or "").strip()
            key = (mrn, panel, collected)
            if key not in groups:
                order.append(key)
                groups[key] = _raw(
                    source_format="csv",
                    record_id=f"csv-{len(order) - 1}",
                    mrn=mrn,
                    patient_name=(row.get("patient_name") or "").strip(),
                    dob=(row.get("dob") or "").strip(),
                    sex=(row.get("sex") or "").strip(),
                    kind="diagnostic",
                    subtype=panel.lower().replace(" ", "_"),
                    title=panel,
                    date=collected,
                    observations=[],
                )
            obs = {
                "name": (row.get("test") or "").strip(),
                "value": (row.get("value") or "").strip(),
                "unit": (row.get("unit") or "").strip() or None,
                "flag": (row.get("flag") or "").strip() or None,
            }
            if obs["name"]:
                groups[key]["observations"].append(obs)

    # Derive a short conclusion listing abnormal analytes (helps summaries + search).
    out = [groups[k] for k in order]
    for rec in out:
        abn = [o["name"] for o in rec["observations"] if o["flag"]]
        rec["conclusion"] = (
            "Abnormal: " + ", ".join(abn) if abn else "All measured analytes within normal limits."
        )
    return out


def load_text(path: str | Path) -> list[dict[str, Any]]:
    """Load '=== RECORD ===' delimited scanned/OCR notes with a small header."""
    text = Path(path).read_text(encoding="utf-8")
    out: list[dict[str, Any]] = []
    blocks = [b.strip() for b in text.split("=== RECORD ===")]
    idx = 0
    for block in blocks:
        # Skip the file-level comment preamble and empty blocks.
        lines = [ln for ln in block.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        if not lines:
            continue

        header: dict[str, str] = {}
        body_lines: list[str] = []
        in_body = False
        header_keys = {"mrn", "patient", "date", "type", "title"}
        for ln in lines:
            if not in_body and ":" in ln and ln.split(":", 1)[0].strip().lower() in header_keys:
                k, v = ln.split(":", 1)
                header[k.strip().lower()] = v.strip()
            else:
                in_body = True
                body_lines.append(ln)

        if not header.get("mrn"):
            continue

        out.append(
            _raw(
                source_format="text",
                record_id=f"text-{idx}",
                mrn=header.get("mrn", ""),
                patient_name=header.get("patient", ""),
                kind="document",
                subtype=header.get("type", "note"),
                title=header.get("title", header.get("type", "Scanned Note")),
                date=header.get("date", ""),
                text=" ".join(body_lines).strip(),
            )
        )
        idx += 1
    return out


def load_all(json_path: str | Path, csv_path: str | Path, text_path: str | Path) -> list[dict[str, Any]]:
    """Load and concatenate all three sample sources."""
    return load_json(json_path) + load_csv(csv_path) + load_text(text_path)
