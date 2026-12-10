"""Пороги полуавтоматической модерации: ровно три исхода, без мёртвых ветвей."""
import pytest

from scraper.tg.decision import (
    STATUS_APPROVED,
    STATUS_PENDING,
    STATUS_REJECTED,
    decide_moderation,
    merged_findings,
)


def _decide(confidence: float, *, educational: bool = True, subject: bool = True):
    return decide_moderation(
        {"is_educational": educational, "confidence": confidence},
        subject_resolved=subject,
    )[0]


def test_approved_only_when_confident_and_subject_known():
    assert _decide(0.95) == STATUS_APPROVED
    assert _decide(0.80) == STATUS_APPROVED


def test_confident_but_subject_unknown_goes_to_pending():
    assert _decide(0.99, subject=False) == STATUS_PENDING


def test_medium_confidence_goes_to_pending():
    assert _decide(0.79) == STATUS_PENDING
    assert _decide(0.45) == STATUS_PENDING


def test_low_confidence_is_rejected():
    assert _decide(0.44) == STATUS_REJECTED
    assert _decide(0.0) == STATUS_REJECTED


def test_not_educational_is_rejected_regardless_of_confidence():
    assert _decide(0.99, educational=False) == STATUS_REJECTED


def test_missing_fields_do_not_crash():
    assert decide_moderation({}, subject_resolved=False)[0] == STATUS_REJECTED
    assert decide_moderation({"confidence": "abc"}, subject_resolved=True)[0] == STATUS_REJECTED


@pytest.mark.parametrize("confidence", [0.0, 0.2, 0.44, 0.45, 0.6, 0.79, 0.8, 0.9, 1.0])
def test_only_three_possible_statuses(confidence: float):
    for subject in (True, False):
        for educational in (True, False):
            status = decide_moderation(
                {"is_educational": educational, "confidence": confidence},
                subject_resolved=subject,
            )[0]
            assert status in {STATUS_APPROVED, STATUS_PENDING, STATUS_REJECTED}


def test_note_is_human_readable():
    status, note = decide_moderation(
        {"is_educational": True, "confidence": 0.5}, subject_resolved=True
    )
    assert status == STATUS_PENDING
    assert "0.50" in note


def test_merged_findings_applies_manual_override():
    findings = {
        "canonical_subject": "new_subject",
        "db_type": "other",
        "manual_override": {"subject_id": 5, "discipline": "Физика", "db_type": "lab"},
    }
    merged = merged_findings(findings)
    assert merged["subject_id"] == 5
    assert merged["discipline"] == "Физика"
    assert merged["db_type"] == "lab"


def test_merged_findings_keeps_original_when_override_empty():
    findings = {"canonical_subject": "Математический анализ", "manual_override": {"discipline": ""}}
    merged = merged_findings(findings)
    assert merged["canonical_subject"] == "Математический анализ"
    assert merged.get("discipline") in (None, "")


def test_merged_findings_without_override_is_copy():
    original = {"confidence": 0.5}
    merged = merged_findings(original)
    merged["confidence"] = 1.0
    assert original["confidence"] == 0.5
