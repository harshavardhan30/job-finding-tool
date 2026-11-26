"""Deterministic matching: strong/weak matches, unknown data, location and experience."""

from __future__ import annotations

import pytest

from app.domain.matching import NEUTRAL, WEIGHTS, match_job
from app.domain.requirements import JobRequirements, SalaryRange
from app.services.profiles import CandidateProfile

PROFILE = CandidateProfile(
    target_roles=["Python Developer", "Backend Engineer"],
    locations=["Bengaluru"],
    skills=["Python", "FastAPI", "PostgreSQL", "Docker", "AWS"],
    experience_min_years=2,
    experience_max_years=5,
    min_salary=1_500_000,
    salary_currency="INR",
    work_arrangement="hybrid",
    education="B.Tech Computer Science",
)


def req(**kw) -> JobRequirements:
    return JobRequirements(**kw)


STRONG = req(
    required_skills=["Python", "FastAPI", "PostgreSQL", "Amazon Web Services"],
    preferred_skills=["Kafka"],
    experience_years_min=3,
    experience_years_max=5,
    work_arrangement="hybrid",
    location="Bangalore Urban, Karnataka, India",
    salary=SalaryRange(min=1_800_000, max=2_400_000, currency="INR"),
)


def test_strong_match() -> None:
    m = match_job(PROFILE, "Senior Python Developer", STRONG)
    assert m.score >= 85 and m.label == "strong"
    assert m.matched_skills == ["Python", "FastAPI", "PostgreSQL", "Amazon Web Services"]
    assert m.missing_skills == [] and m.missing_preferred_skills == ["Kafka"]
    assert m.blockers == []
    assert all(c.score is not None for c in m.components.values())
    assert m.components["role"].score == 1.0
    assert m.components["location"].score == 1.0  # Bangalore == Bengaluru
    assert m.explanation.startswith("Strong match")


def test_weak_match() -> None:
    job = req(
        required_skills=["Java", "Spring Boot", "Kafka", "Kubernetes"],
        experience_years_min=10,
        work_arrangement="onsite",
        location="Pune, Maharashtra, India",
        salary=SalaryRange(min=600_000, max=900_000, currency="INR"),
    )
    m = match_job(PROFILE, "Principal Java Architect", job)
    assert m.score < 30 and m.label == "weak"
    assert m.matched_skills == []
    assert m.missing_skills == ["Java", "Spring Boot", "Kafka", "Kubernetes"]
    assert len(m.blockers) >= 3
    assert any("10+" in b for b in m.blockers)
    assert any("outside your preferred locations" in b for b in m.blockers)
    assert any("below your" in b for b in m.blockers)
    assert STRONG_SCORE() > m.score


def STRONG_SCORE() -> int:
    return match_job(PROFILE, "Python Developer", STRONG).score


# --- missing data is neutral ----------------------------------------------------------


def test_unknown_dimensions_are_neutral_not_failures() -> None:
    m = match_job(PROFILE, "Python Developer", req())
    unknown = {k for k, c in m.components.items() if c.score is None}
    assert unknown == {"skills", "experience", "location", "salary", "work_arrangement"}
    expected = WEIGHTS["role"] * 1.0 + sum(WEIGHTS[k] * NEUTRAL for k in unknown)
    assert m.score == round(expected * 100)
    assert m.blockers == [] and m.missing_skills == []


def test_unknown_scores_above_known_failure() -> None:
    failing = match_job(PROFILE, "Python Developer", req(location="Paris, France", experience_years_min=12))
    unknown = match_job(PROFILE, "Python Developer", req())
    assert unknown.score > failing.score


def test_empty_profile_dimensions_are_neutral() -> None:
    bare = CandidateProfile(target_roles=["Python Developer"])
    m = match_job(bare, "Python Developer", STRONG)
    assert m.components["skills"].score is None
    assert m.components["experience"].score is None
    assert m.components["location"].score is None
    assert m.components["salary"].score is None
    assert m.blockers == []


def test_salary_needs_matching_currency() -> None:
    usd = req(salary=SalaryRange(min=100_000, max=140_000, currency="USD"))
    assert match_job(PROFILE, "x", usd).components["salary"].score is None
    no_currency_profile = PROFILE.model_copy(update={"salary_currency": None})
    assert match_job(no_currency_profile, "x", STRONG).components["salary"].score is None


def test_salary_below_minimum_is_a_blocker_above_is_fine() -> None:
    low = match_job(PROFILE, "x", req(salary=SalaryRange(min=500_000, max=900_000, currency="INR")))
    assert low.components["salary"].score < 0.5 and any("below your" in b for b in low.blockers)
    ok = match_job(PROFILE, "x", req(salary=SalaryRange(min=1_000_000, max=2_000_000, currency="INR")))
    assert ok.components["salary"].score == 1.0 and ok.blockers == []
    floor_only = match_job(PROFILE, "x", req(salary=SalaryRange(min=900_000, currency="INR")))
    assert floor_only.components["salary"].score == 0.6 and floor_only.blockers == []


# --- location ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "location, score",
    [
        ("Bengaluru, Karnataka, India", 1.0),
        ("Bangalore", 1.0),
        ("Hyderabad, Pune, Bengaluru", 1.0),
        ("Pune, Maharashtra, India", 0.0),
    ],
)
def test_location_differences(location, score) -> None:
    m = match_job(PROFILE, "x", req(location=location))
    assert m.components["location"].score == score
    assert bool(m.blockers) == (score == 0.0)


def test_remote_job_is_acceptable_but_not_perfect_for_city_candidate() -> None:
    m = match_job(PROFILE, "x", req(location="Anywhere", remote_ok=True, work_arrangement="remote"))
    assert m.components["location"].score == 0.8


def test_remote_scope_outside_candidate_region_is_discounted() -> None:
    m = match_job(PROFILE, "x", req(location="NY / Remote (US)", remote_ok=True, remote_scope="US"))
    assert m.components["location"].score == 0.4


def test_remote_preference_prefers_remote_jobs() -> None:
    profile = PROFILE.model_copy(update={"locations": ["Remote"], "work_arrangement": "remote"})
    remote = match_job(profile, "x", req(location="Anywhere", remote_ok=True, work_arrangement="remote"))
    office = match_job(profile, "x", req(location="Pune", work_arrangement="onsite"))
    assert remote.components["location"].score == 1.0
    assert office.components["location"].score == 0.0
    assert any("Not remote" in b for b in office.blockers)
    assert any("Onsite role" in b for b in office.blockers)


def test_unknown_job_location_is_neutral() -> None:
    m = match_job(PROFILE, "x", req(location=None))
    assert m.components["location"].score is None


# --- experience --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "lo, hi, score, blocker",
    [
        (2, 4, 1.0, False),  # inside the range
        (3, None, 1.0, False),
        (0, 2, 0.85, False),  # starts below, overlaps
        (6, None, 0.6, False),  # one year above: soft penalty
        (7, None, 0.35, True),  # two above
        (10, None, 0.1, True),  # far above
        (None, 1, 0.7, False),  # job wants less than the candidate range
    ],
)
def test_experience_mismatch(lo, hi, score, blocker) -> None:
    m = match_job(PROFILE, "x", req(experience_years_min=lo, experience_years_max=hi))
    assert m.components["experience"].score == score
    assert bool(m.blockers) == blocker


def test_senior_title_without_years_warns_junior_candidates() -> None:
    junior = PROFILE.model_copy(update={"experience_min_years": 0, "experience_max_years": 2})
    m = match_job(junior, "Staff Engineer", req(seniority="staff"))
    assert m.components["experience"].score is None
    assert any("Staff-level" in b for b in m.blockers)
    assert match_job(PROFILE, "Staff Engineer", req(seniority="staff")).blockers == []


def test_education_blocker_only_when_required_level_is_higher() -> None:
    masters = req(education_level="master")
    assert any("master" in b for b in match_job(PROFILE, "x", masters).blockers)
    assert match_job(PROFILE, "x", req(education_level="bachelor")).blockers == []
    no_edu = PROFILE.model_copy(update={"education": None})
    assert match_job(no_edu, "x", masters).blockers == []


# --- role & skills ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "title, lo, hi",
    [
        ("Senior Python Developer", 1.0, 1.0),
        ("Backend Engineer (Python)", 1.0, 1.0),
        ("Back-End Software Engineer", 1.0, 1.0),
        ("Data Engineer", 0.1, 0.4),  # shares only the generic word
        ("Marketing Manager", 0.0, 0.0),
    ],
)
def test_role_match(title, lo, hi) -> None:
    score = match_job(PROFILE, title, req()).components["role"].score
    assert lo <= score <= hi


def test_skill_aliases_and_implications() -> None:
    profile = CandidateProfile(skills=["postgres", "Django", "amazon web services"])
    job = req(required_skills=["PostgreSQL", "SQL", "Python", "AWS", "Go"])
    m = match_job(profile, "x", job)
    assert m.matched_skills == ["PostgreSQL", "SQL", "Python", "AWS"]
    assert m.missing_skills == ["Go"]


def test_other_skills_can_match_but_never_count_as_missing() -> None:
    profile = CandidateProfile(skills=["Wellness"])
    job = req(required_skills=["Rust"], other_skills=["Wellness", "Analytics"])
    m = match_job(profile, "x", job)
    assert m.matched_skills == ["Wellness"] and m.missing_skills == ["Rust"]


def test_preferred_skills_weigh_less_than_required() -> None:
    profile = CandidateProfile(skills=["Python"])
    required = match_job(profile, "x", req(required_skills=["Python", "Go"]))
    preferred = match_job(profile, "x", req(required_skills=["Python"], preferred_skills=["Go"]))
    assert preferred.components["skills"].score > required.components["skills"].score


def test_score_is_bounded_and_deterministic() -> None:
    a = match_job(PROFILE, "Python Developer", STRONG)
    b = match_job(PROFILE, "Python Developer", STRONG)
    assert a == b and 0 <= a.score <= 100


def test_explanation_keeps_role_name_casing_and_lists_gaps() -> None:
    job = req(required_skills=["Python", "Go"], location="Bengaluru")
    m = match_job(PROFILE, "Python Developer", job)
    assert "title fits 'Python Developer'" in m.explanation
    assert "Missing: Go." in m.explanation
