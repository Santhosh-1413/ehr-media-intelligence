"""Validate FHIR R4B Bundles and surface errors in a clear report.

Validation is done by re-parsing the serialized bundle through the
``fhir.resources`` R4B models (Pydantic v2). Any structural or type error is
collected with its JSON path so problems are easy to locate.
"""

from __future__ import annotations

from typing import Any

from fhir.resources.R4B.bundle import Bundle
from pydantic import ValidationError


def validate_bundle_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Validate one bundle dict. Returns {valid, resource_count, errors:[...]}."""
    errors: list[dict[str, str]] = []
    try:
        bundle = Bundle.model_validate(data)
        resource_count = len(bundle.entry or [])
    except ValidationError as exc:
        resource_count = len(data.get("entry", []) or [])
        for err in exc.errors():
            errors.append(
                {
                    "path": ".".join(str(x) for x in err.get("loc", [])),
                    "message": err.get("msg", ""),
                    "type": err.get("type", ""),
                }
            )
    return {"valid": not errors, "resource_count": resource_count, "errors": errors}


def validate_bundles(bundles: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Validate a mapping of patient_id -> bundle dict; build a summary report."""
    per_patient: dict[str, Any] = {}
    total_errors = 0
    valid_count = 0
    for pid, data in bundles.items():
        result = validate_bundle_dict(data)
        per_patient[pid] = result
        total_errors += len(result["errors"])
        valid_count += 1 if result["valid"] else 0
    return {
        "bundle_count": len(bundles),
        "valid_bundles": valid_count,
        "invalid_bundles": len(bundles) - valid_count,
        "total_errors": total_errors,
        "per_patient": per_patient,
    }


def format_report(report: dict[str, Any]) -> str:
    """Render the validation report as human-readable text."""
    lines = [
        "FHIR R4B Validation Report",
        "=" * 40,
        f"Bundles:        {report['bundle_count']}",
        f"Valid:          {report['valid_bundles']}",
        f"Invalid:        {report['invalid_bundles']}",
        f"Total errors:   {report['total_errors']}",
        "",
    ]
    for pid, result in report["per_patient"].items():
        status = "OK" if result["valid"] else "FAIL"
        lines.append(f"[{status}] {pid}: {result['resource_count']} resources")
        for err in result["errors"]:
            lines.append(f"    - {err['path']}: {err['message']}")
    return "\n".join(lines)
