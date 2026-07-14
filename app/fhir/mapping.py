"""Map canonical patients to HL7 FHIR R4B resources.

Produces four resource types (three required + Observation for richer references):
Patient, Encounter, DocumentReference, DiagnosticReport (+ Observation).

References use relative ``ResourceType/id`` form, matching each Bundle entry's
``fullUrl`` so ``subject`` and ``encounter`` links resolve within the Bundle.
"""

from __future__ import annotations

import base64
from datetime import date
from typing import Optional

from fhir.resources.R4B.attachment import Attachment
from fhir.resources.R4B.codeableconcept import CodeableConcept
from fhir.resources.R4B.coding import Coding
from fhir.resources.R4B.diagnosticreport import DiagnosticReport
from fhir.resources.R4B.documentreference import (
    DocumentReference,
    DocumentReferenceContent,
    DocumentReferenceContext,
)
from fhir.resources.R4B.encounter import Encounter
from fhir.resources.R4B.humanname import HumanName
from fhir.resources.R4B.identifier import Identifier
from fhir.resources.R4B.observation import Observation as FhirObservation
from fhir.resources.R4B.patient import Patient
from fhir.resources.R4B.reference import Reference

from app.models import CanonicalPatient, MediaRecord, Observation

MRN_SYSTEM = "urn:oid:2.16.840.1.113883.19.5"  # example MRN identifier system
INTERP_SYSTEM = "http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation"
ENCOUNTER_CLASS = Coding(
    system="http://terminology.hl7.org/CodeSystem/v3-ActCode",
    code="AMB",
    display="ambulatory",
)

_INTERP = {
    "H": ("H", "High"),
    "HH": ("HH", "Critical high"),
    "L": ("L", "Low"),
    "LL": ("LL", "Critical low"),
    "A": ("A", "Abnormal"),
    "AA": ("AA", "Critical abnormal"),
}


# --- id helpers -------------------------------------------------------------

def patient_id(p: CanonicalPatient) -> str:
    return f"pt-{p.mrn}"


def encounter_id(p: CanonicalPatient) -> str:
    return f"enc-{p.mrn}"


def _ref(resource_type: str, rid: str) -> Reference:
    return Reference(reference=f"{resource_type}/{rid}")


def _instant(d: Optional[date]) -> Optional[str]:
    return f"{d.isoformat()}T00:00:00+00:00" if d else None


# --- resource builders ------------------------------------------------------


def to_patient(p: CanonicalPatient) -> Patient:
    name = HumanName(text=p.full_name)
    if p.family_name:
        name.family = p.family_name
    if p.given_name:
        name.given = [g for g in p.given_name.split(" ") if g]
    return Patient(
        id=patient_id(p),
        identifier=[Identifier(system=MRN_SYSTEM, value=p.mrn)],
        active=True,
        name=[name],
        gender=p.gender,
        birthDate=p.birth_date.isoformat() if p.birth_date else None,
    )


def to_encounter(p: CanonicalPatient) -> Encounter:
    return Encounter(
        id=encounter_id(p),
        status="finished",
        class_fhir=ENCOUNTER_CLASS,
        subject=_ref("Patient", patient_id(p)),
    )


def to_document_reference(p: CanonicalPatient, rec: MediaRecord) -> DocumentReference:
    data = base64.b64encode((rec.searchable_text or rec.title).encode("utf-8")).decode("ascii")
    content = DocumentReferenceContent(
        attachment=Attachment(
            contentType="text/plain",
            data=data,
            title=rec.title,
        )
    )
    doc = DocumentReference(
        id=f"doc-{rec.record_id}",
        status="current",
        type=CodeableConcept(text=rec.subtype.replace("_", " ").title()),
        subject=_ref("Patient", patient_id(p)),
        content=[content],
        description=rec.title,
        context=DocumentReferenceContext(encounter=[_ref("Encounter", encounter_id(p))]),
    )
    if rec.date:
        doc.date = _instant(rec.date)
    return doc


def _observation(p: CanonicalPatient, rec: MediaRecord, obs: Observation, idx: int) -> FhirObservation:
    fobs = FhirObservation(
        id=f"obs-{rec.record_id}-{idx}",
        status="final",
        code=CodeableConcept(text=obs.name),
        subject=_ref("Patient", patient_id(p)),
        valueString=f"{obs.value}{(' ' + obs.unit) if obs.unit else ''}".strip(),
    )
    if rec.date:
        fobs.effectiveDateTime = rec.date.isoformat()
    if obs.flag and obs.flag.upper() in _INTERP:
        code, display = _INTERP[obs.flag.upper()]
        fobs.interpretation = [
            CodeableConcept(coding=[Coding(system=INTERP_SYSTEM, code=code, display=display)])
        ]
    return fobs


def to_diagnostic_report(
    p: CanonicalPatient, rec: MediaRecord
) -> tuple[DiagnosticReport, list[FhirObservation]]:
    observations = [_observation(p, rec, o, i) for i, o in enumerate(rec.observations)]
    report = DiagnosticReport(
        id=f"dr-{rec.record_id}",
        status="final",
        code=CodeableConcept(text=rec.title),
        subject=_ref("Patient", patient_id(p)),
        encounter=_ref("Encounter", encounter_id(p)),
        conclusion=rec.conclusion,
        result=[_ref("Observation", o.id) for o in observations] or None,
    )
    if rec.date:
        report.effectiveDateTime = rec.date.isoformat()
    return report, observations
