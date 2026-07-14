"""Prompt templates for clinical summarization (Task 3).

Prompt-engineering choices:
* Hard word budget (<200 words) stated up front and reinforced.
* "Use ONLY the information provided" to reduce hallucination.
* The structured facts (chief concern, diagnoses, media, anomalies) are
  extracted deterministically from the FHIR data and handed to the model, so the
  LLM's job is faithful prose, not clinical inference.
"""

from __future__ import annotations

from app import config

SYSTEM_PROMPT = (
    "You are a clinical documentation assistant that writes concise summaries of a "
    "patient's media/document history for a busy clinician. Rules:\n"
    f"- Keep the summary UNDER {config.SUMMARY_WORD_LIMIT} words.\n"
    "- Use ONLY the information provided in the context. Do not invent findings, "
    "diagnoses, medications, or dates.\n"
    "- Be factual and neutral; no treatment recommendations of your own.\n"
    "- Cover, in flowing prose: the chief concern, key diagnoses, recent imaging/lab "
    "records, and any flagged anomalies.\n"
    "- Output the summary text only — no preamble, headings, or bullet lists."
)


def build_user_prompt(context_text: str) -> str:
    return (
        "Write the clinical summary paragraph for the following patient based strictly "
        "on this context:\n\n"
        f"{context_text}\n\n"
        f"Remember: under {config.SUMMARY_WORD_LIMIT} words, prose only, no invented facts."
    )
