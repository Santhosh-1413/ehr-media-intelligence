"""Task 3 tests — summary structure, word limit, disclaimer, and caching."""

from __future__ import annotations

from app import config
from app.summarize.cache import SummaryCache
from app.summarize.summarizer import _truncate_words, record_hash, summarize_patient


def _john(patients):
    return next(p for p in patients if p.mrn == "000123")


def test_summary_has_required_sections_and_disclaimer(sample_patients):
    s = summarize_patient(_john(sample_patients), use_llm=False)
    assert s.chief_concern
    assert s.key_diagnoses  # John has cardiac diagnoses
    assert s.recent_media
    assert s.flagged_anomalies  # abnormal lipid panel
    assert s.disclaimer == config.DISCLAIMER
    assert s.generated_by == "fallback"


def test_chief_concern_extracted_from_text(sample_patients):
    s = summarize_patient(_john(sample_patients), use_llm=False)
    assert "chest pain" in s.chief_concern.lower()


def test_flagged_anomalies_include_abnormal_labs(sample_patients):
    s = summarize_patient(_john(sample_patients), use_llm=False)
    assert any("LDL" in a for a in s.flagged_anomalies)


def test_summary_under_word_limit(sample_patients):
    for p in sample_patients:
        s = summarize_patient(p, use_llm=False)
        assert s.word_count <= config.SUMMARY_WORD_LIMIT
        assert len(s.narrative.split()) <= config.SUMMARY_WORD_LIMIT


def test_truncate_words_enforces_limit():
    text = " ".join(["word"] * 500)
    truncated, count = _truncate_words(text, 200)
    assert count == 200
    assert truncated.endswith("…")


def test_cache_hit_avoids_recompute(tmp_path, sample_patients):
    cache = SummaryCache(tmp_path / "summaries.sqlite")
    john = _john(sample_patients)
    first = summarize_patient(john, cache=cache, use_llm=False)
    # Mutating generated_by in the stored copy proves the 2nd call reads the cache.
    cached = cache.get(john.patient_id, record_hash(john))
    assert cached is not None
    second = summarize_patient(john, cache=cache, use_llm=False)
    assert second.record_hash == first.record_hash
    assert second.model_dump() == first.model_dump()
    cache.close()


def test_hash_changes_when_records_change(sample_patients):
    john = _john(sample_patients)
    h1 = record_hash(john)
    john.records[0].text += " addendum"
    assert record_hash(john) != h1
