"""Unit tests for the weighted matching ("Benjamin Fix") and the IT-only filter."""
import pytest

from app.services.ml_service import SkillData, calculate_weighted_match, get_skill_gap_analysis
from app.services.onet_ingest import (
    filter_it_occupations,
    get_default_it_occupations,
    is_it_occupation,
)


def tech(name, i=0):
    return SkillData(id=i, name=name, is_technical=True)


def soft(name, i=0):
    return SkillData(id=i, name=name, is_technical=False)


JOB = [tech("Python"), tech("SQL"), tech("Docker"), soft("Communication")]


def test_technical_skills_count_double():
    # 2 tech matches (2*2) out of 3 tech (3*2) + 1 soft (1) = 4/7
    result = calculate_weighted_match([tech("Python"), tech("SQL")], JOB)
    assert result.score == pytest.approx(4 / 7)


def test_candidate_with_all_it_skills_scores_85_plus():
    result = calculate_weighted_match([tech("Python"), tech("SQL"), tech("Docker")], JOB)
    assert result.score == pytest.approx(6 / 7)
    assert result.score >= 0.85


def test_generic_soft_match_scores_low():
    result = calculate_weighted_match([soft("Communication")], JOB)
    assert result.score == pytest.approx(1 / 7)
    assert result.score < 0.2


def test_full_match_is_100_percent():
    assert calculate_weighted_match(JOB, JOB).score == pytest.approx(1.0)


def test_extra_candidate_skills_do_not_change_score():
    base = calculate_weighted_match([tech("Python")], JOB).score
    extra = calculate_weighted_match([tech("Python"), tech("Rust"), soft("Leadership")], JOB).score
    assert extra == pytest.approx(base)


def test_matching_ignores_case():
    result = calculate_weighted_match([tech("python"), tech("sql")], JOB)
    assert result.matched_technical == ["Python", "SQL"]


def test_no_requirements_scores_zero():
    assert calculate_weighted_match([tech("Python")], []).score == 0.0


def test_breakdown_lists_matched_and_missing():
    result = calculate_weighted_match([tech("Python"), soft("Communication")], JOB)
    assert result.matched_technical == ["Python"]
    assert result.missing_technical == ["SQL", "Docker"]
    assert result.matched_soft == ["Communication"]
    assert result.missing_soft == []
    assert result.technical_score == pytest.approx(1 / 3)
    assert result.soft_score == pytest.approx(1.0)


def test_skill_gap_radar_data():
    gap = get_skill_gap_analysis([tech("Python"), tech("Rust")], JOB)
    by_skill = {row["skill"]: row for row in gap["radar_data"]}
    assert by_skill["Python"]["candidate"] == 1 and by_skill["Python"]["required"] == 1
    assert by_skill["SQL"]["candidate"] == 0 and by_skill["SQL"]["required"] == 1
    assert by_skill["Rust"]["candidate"] == 1 and by_skill["Rust"]["required"] == 0
    assert gap["overall_score"] == round(2 / 7 * 100, 1)


@pytest.mark.parametrize("soc,expected", [
    ("15-1252", True),   # Software Developers
    ("15-2051", True),   # Data Scientists
    ("11-1011", False),  # Chief Executives
    ("29-1141", False),  # Registered Nurses
    ("", False),
])
def test_it_filter(soc, expected):
    assert is_it_occupation(soc) is expected


def test_filter_drops_non_it_occupations():
    mixed = [{"soc_code": "15-1252"}, {"soc_code": "11-1011"}, {"title": "no code"}]
    assert filter_it_occupations(mixed) == [{"soc_code": "15-1252"}]


def test_default_occupations_are_all_it():
    assert all(o["soc_code"].startswith("15-") for o in get_default_it_occupations())


def test_agile_scrum_is_a_soft_skill():
    from app.services.onet_ingest import get_default_skills
    skills = {s["name"]: s for s in get_default_skills()}
    assert skills["Agile/Scrum"]["is_technical"] is False
