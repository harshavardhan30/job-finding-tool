"""Deterministic requirement extraction (no DB, no network)."""

from __future__ import annotations

import pytest

from app.domain.requirements import clean_text, extract_requirements, parse_salary
from app.domain.skills import canonical_skill, find_skills, same_skill


def extract(**overrides):
    base = dict(
        title="Engineer",
        description=None,
        location=None,
        work_arrangement=None,
        salary=None,
        experience=None,
        skills=None,
    )
    base.update(overrides)
    return extract_requirements(**base)


def test_empty_job_yields_nothing_invented() -> None:
    req = extract()
    assert req.required_skills == [] and req.preferred_skills == []
    assert req.experience_years_min is None and req.experience_years_max is None
    assert req.seniority is None and req.education_level is None
    assert req.work_arrangement is None and req.remote_ok is False
    assert req.salary is None and req.must_have == [] and req.nice_to_have == []
    assert req.provenance == {}


# --- salary -------------------------------------------------------------------


@pytest.mark.parametrize(
    "salary, lo, hi, currency",
    [
        ({"raw": "₹14L – ₹16L • No equity", "currency": "INR", "hasEquity": False}, 1_400_000, 1_600_000, "INR"),
        ({"raw": "$100K - $140K", "min": 100000, "max": 140000, "currency": "USD"}, 100_000, 140_000, "USD"),
        ({"raw": "₹2,500,000.00/yr - ₹5,000,000.00/yr"}, 2_500_000, 5_000_000, "INR"),
        # Structured min/max are wrong (1, 1); the raw string is right.
        ({"raw": "₹1M - ₹2.5M INR", "min": 1, "max": 1, "currency": "INR"}, 1_000_000, 2_500_000, "INR"),
        # Raw has no unit ("€75 - €95"), structured values are plausible.
        ({"raw": "€75 - €95 EUR", "min": 75000, "max": 95000, "currency": "EUR"}, 75_000, 95_000, "EUR"),
        ({"min": 70, "currency": "USD", "unit": "HOUR"}, None, None, None),  # 70/h = 145,600/yr
    ],
)
def test_salary_parsing(salary, lo, hi, currency) -> None:
    parsed = parse_salary(salary)
    if lo is None and hi is None:
        assert parsed is not None and parsed.min == 70 * 2080
        return
    assert parsed is not None
    assert (parsed.min, parsed.max, parsed.currency) == (lo, hi, currency)


@pytest.mark.parametrize(
    "salary",
    [
        None,
        {},
        {"raw": "No equity", "hasEquity": False},
        {"label": "Not Disclosed", "minimum": 0, "maximum": 0, "currency": "INR"},
        {"min": 1, "max": 1, "currency": "INR"},  # implausible without a usable raw string
        {"raw": "Competitive"},
    ],
)
def test_unusable_salary_is_unknown(salary) -> None:
    assert parse_salary(salary) is None


# --- experience / seniority -----------------------------------------------------


def test_structured_experience_wins() -> None:
    req = extract(experience={"years_min": 3, "years_max": 6}, description="10+ years of experience")
    assert (req.experience_years_min, req.experience_years_max) == (3, 6)
    assert req.provenance["experience"] == "structured"


def test_naukri_style_string_experience() -> None:
    req = extract(experience={"text": "5-10 Yrs", "minimum": "5", "maximum": "10"})
    assert (req.experience_years_min, req.experience_years_max) == (5, 10)


def test_non_numeric_level_is_not_years() -> None:
    req = extract(experience={"level": "Not Applicable"})
    assert req.experience_years_min is None and req.seniority is None


def test_experience_from_description_with_corrupted_dash() -> None:
    desc = "Requirements: 2�5 years of hands-on experience in backend development using Python."
    req = extract(description=desc)
    assert (req.experience_years_min, req.experience_years_max) == (2, 5)
    assert req.provenance["experience"] == "description"


def test_unrelated_years_are_ignored() -> None:
    req = extract(description="About us: founded 12 years ago, we love puzzles.")
    assert req.experience_years_min is None


@pytest.mark.parametrize(
    "title, expected",
    [
        ("Senior Python Developer", "senior"),
        ("Sr. Backend Engineer", "senior"),
        ("SDE III", "senior"),
        ("Staff Backend Engineer", "staff"),
        ("Principal Engineer", "principal"),
        ("Junior Developer", "junior"),
        ("Backend Engineer", None),
    ],
)
def test_seniority_from_title(title, expected) -> None:
    assert extract(title=title).seniority == expected


def test_seniority_from_linkedin_level() -> None:
    assert extract(experience={"level": "Mid-Senior level"}).seniority == "mid-senior"


# --- skills & sections ---------------------------------------------------------------


def test_aliases_are_canonicalised() -> None:
    assert canonical_skill("postgres") == "PostgreSQL"
    assert canonical_skill("k8s") == "Kubernetes"
    assert same_skill("Node", "nodejs") and same_skill("AWS", "Amazon Web Services")
    assert not same_skill("Java", "JavaScript")


def test_find_skills_respects_word_boundaries() -> None:
    assert find_skills("We use JavaScript and Java daily") == ["JavaScript", "Java"]
    assert find_skills("the rest of the team will go home") == []
    assert find_skills("Experience with Node.js, C++ and C#") == ["Node.js", "C++", "C#"]


def test_structured_skills_split_known_from_other() -> None:
    req = extract(skills=["python", "Postgres", "Wellness", "Python Development"])
    assert req.required_skills == ["Python", "PostgreSQL"]
    assert req.other_skills == ["Wellness"]


def test_sections_split_required_and_nice_to_have() -> None:
    desc = (
        "About us: we love Rust and puzzles.\n"
        "What You'll Do:\n- Build APIs\n"
        "Requirements:\n- 3+ years of experience with Python\n- Strong SQL skills\n"
        "Nice to have:\n- Experience with Kafka\n- Knowledge of Kubernetes\n"
    )
    req = extract(description=desc)
    assert req.required_skills == ["Python", "SQL"]
    assert req.preferred_skills == ["Kafka", "Kubernetes"]
    assert any("Strong SQL" in m for m in req.must_have)
    assert any("Kafka" in n for n in req.nice_to_have)
    assert (req.experience_years_min, req.experience_years_max) == (3, None)


def test_inline_headings_without_newlines() -> None:
    desc = "Key Responsibilities: Build things in Go. Minimum Qualifications: BTech in CS. Preferred: Docker experience."
    req = extract(description=desc)
    assert req.education_level == "bachelor"
    assert "Docker" in req.preferred_skills
    assert any("BTech" in m for m in req.must_have)


def test_preferred_marker_inside_requirements_moves_item() -> None:
    req = extract(description="Requirements:\n- Python\n- Terraform is a plus")
    assert "Terraform" in req.preferred_skills and "Terraform" not in req.required_skills


def test_title_skill_is_required() -> None:
    assert extract(title="Python Developer").required_skills == ["Python"]


def test_html_description_is_cleaned() -> None:
    desc = "<p>Requirements:</p><ul><li>Python &amp; Django</li><li>SQL</li></ul>"
    assert clean_text(desc).splitlines()[0] == "Requirements:"
    assert extract(description=desc).required_skills == ["Python", "Django", "SQL"]


# --- education / arrangement / location --------------------------------------------------


def test_education_takes_minimum_accepted_level() -> None:
    req = extract(description="Qualifications:\n- Bachelor's or Master's degree in Computer Science")
    assert req.education_level == "bachelor"


def test_education_in_nice_to_have_is_not_required() -> None:
    assert extract(description="Nice to have:\n- PhD in ML").education_level is None


@pytest.mark.parametrize(
    "structured, expected",
    [("office", "onsite"), ("hybrid", "hybrid"), ("Remote", "remote"), ("onsite", "onsite"), (None, None)],
)
def test_structured_work_arrangement(structured, expected) -> None:
    assert extract(work_arrangement=structured).work_arrangement == expected


def test_remote_in_location_sets_remote_ok_and_scope() -> None:
    req = extract(location="New York, NY, US / Remote (US)")
    assert req.remote_ok is True and req.remote_scope == "US"
    assert req.work_arrangement is None  # ambiguous: office or remote


def test_arrangement_from_unambiguous_description_phrase() -> None:
    assert extract(description="This is a hybrid role.").work_arrangement == "hybrid"
    assert extract(description="Hybrid or work from office").work_arrangement is None


def test_rust_and_swift_need_exact_capitalisation() -> None:
    assert find_skills("Systems work in Rust and Swift") == ["Rust", "Swift"]
    assert find_skills("rust on the pipes, swift delivery, agile team") == ["Agile"]


def test_taxonomy_breadcrumbs_are_not_requirements() -> None:
    req = extract(description="Primary skills:Technology->OpenSystem->Python - OpenSystem. Requirements: Strong SQL knowledge")
    assert all("->" not in m for m in req.must_have)
