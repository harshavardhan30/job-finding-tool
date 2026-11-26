"""Deterministic candidate <-> job matching.

Each dimension yields a score in [0, 1], or ``None`` when either side has no data.
``None`` is neutral: it is scored as ``NEUTRAL`` (never as a failure) and reported
as unknown, so sparse jobs are neither rewarded nor punished.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from app.domain.locations import location_terms
from app.domain.requirements import EDUCATION_LEVELS, _EDU_PATTERNS, JobRequirements
from app.domain.skills import canonical_skill, skill_key
from app.services.profiles import CandidateProfile

NEUTRAL = 0.5
WEIGHTS = {
    "skills": 0.30,
    "role": 0.25,
    "experience": 0.15,
    "location": 0.15,
    "salary": 0.10,
    "work_arrangement": 0.05,
}

# Knowing the specific tool satisfies the general requirement.
_IMPLIES: dict[str, tuple[str, ...]] = {
    "SQL": ("PostgreSQL", "MySQL", "SQL Server"),
    "Python": ("Django", "Flask", "FastAPI", "Pandas", "NumPy", "Celery", "Pytest"),
    "JavaScript": ("TypeScript", "React", "Next.js", "Vue.js", "Angular", "Node.js"),
    "REST API": ("FastAPI", "Django", "Flask"),
}


class Component(BaseModel):
    score: float | None = Field(description="0..1, or null when unknown")
    note: str | None = None


class MatchResult(BaseModel):
    score: int
    label: Literal["strong", "good", "partial", "weak"]
    components: dict[str, Component]
    matched_skills: list[str]
    missing_skills: list[str]
    missing_preferred_skills: list[str]
    blockers: list[str]
    explanation: str


# --- role ----------------------------------------------------------------------

_TOKEN_CANON = {
    "developer": "engineer", "dev": "engineer", "programmer": "engineer", "sde": "software engineer",
    "swe": "software engineer", "back": "backend", "front": "frontend", "full": "fullstack",
    "end": "", "stack": "", "engineers": "engineer", "developers": "engineer",
}
_DROP = {
    "senior", "sr", "junior", "jr", "lead", "staff", "principal", "associate", "intern", "i", "ii",
    "iii", "iv", "the", "a", "an", "and", "of", "for", "with", "at", "in", "remote", "or", "to",
}
_GENERIC = {"engineer", "software", "engineering"}
GENERIC_WEIGHT = 0.25  # sharing only "engineer" is a weak role signal


def _title_tokens(text: str) -> set[str]:
    text = re.sub(r"back[\s-]?end", "backend", text.lower())
    text = re.sub(r"front[\s-]?end", "frontend", text)
    text = re.sub(r"full[\s-]?stack", "fullstack", text)
    tokens: set[str] = set()
    for raw in re.split(r"[^a-z0-9+#.]+", text):
        tok = raw.strip(".")
        if not tok or tok in _DROP:
            continue
        for part in _TOKEN_CANON.get(tok, tok).split():
            tokens.add(part)
    return tokens


def _role(profile: CandidateProfile, title: str) -> Component:
    if not profile.target_roles:
        return Component(score=None)
    title_tokens = _title_tokens(title)
    best, best_role = -1.0, None
    for role in profile.target_roles:
        tokens = _title_tokens(role)
        if not tokens:
            continue
        total = sum(GENERIC_WEIGHT if t in _GENERIC else 1.0 for t in tokens)
        hit = sum((GENERIC_WEIGHT if t in _GENERIC else 1.0) for t in tokens if t in title_tokens)
        if hit / total > best:
            best, best_role = hit / total, role
    if best_role is None:
        return Component(score=None)
    note = (
        f"Title fits '{best_role}'" if best >= 0.99
        else f"Title partly fits '{best_role}'" if best > 0 else "Title does not match your target roles"
    )
    return Component(score=round(best, 3), note=note)


# --- skills --------------------------------------------------------------------


def _key(skill: str) -> str:
    return skill_key(canonical_skill(skill))


def _profile_skill_keys(skills: list[str]) -> set[str]:
    keys = {skill_key(canonical_skill(s)) for s in skills}
    for general, specifics in _IMPLIES.items():
        if any(_key(s) in keys for s in specifics):
            keys.add(skill_key(general))
    return keys


def _skills(profile: CandidateProfile, req: JobRequirements) -> tuple[Component, list[str], list[str], list[str]]:
    if not profile.skills or not (req.required_skills or req.preferred_skills):
        matched = []
        if profile.skills:
            keys = _profile_skill_keys(profile.skills)
            matched = [s for s in req.other_skills if _key(s) in keys]
        return Component(score=None, note=None), matched, [], []
    keys = _profile_skill_keys(profile.skills)
    req_hit = [s for s in req.required_skills if _key(s) in keys]
    pref_hit = [s for s in req.preferred_skills if _key(s) in keys]
    other_hit = [s for s in req.other_skills if _key(s) in keys]
    missing = [s for s in req.required_skills if _key(s) not in keys]
    missing_pref = [s for s in req.preferred_skills if _key(s) not in keys]
    denominator = len(req.required_skills) + 0.5 * len(req.preferred_skills)
    score = (len(req_hit) + 0.5 * len(pref_hit)) / denominator
    if req.required_skills:
        note = f"{len(req_hit)} of {len(req.required_skills)} required skills"
    else:
        note = f"{len(pref_hit)} of {len(req.preferred_skills)} preferred skills"
    return Component(score=round(score, 3), note=note), req_hit + pref_hit + other_hit, missing, missing_pref


# --- experience ------------------------------------------------------------------


def _fmt(n: float) -> str:
    return str(int(n)) if float(n).is_integer() else f"{n:g}"


def _experience(profile: CandidateProfile, req: JobRequirements, blockers: list[str]) -> Component:
    cmin, cmax = profile.experience_min_years, profile.experience_max_years
    jmin, jmax = req.experience_years_min, req.experience_years_max
    if (cmin is None and cmax is None) or (jmin is None and jmax is None):
        return Component(score=None)
    job_txt = (
        f"{_fmt(jmin)}-{_fmt(jmax)} years" if jmin is not None and jmax is not None
        else f"{_fmt(jmin)}+ years" if jmin is not None else f"up to {_fmt(jmax)} years"  # type: ignore[arg-type]
    )
    cand_txt = (
        f"{_fmt(cmin)}-{_fmt(cmax)}" if cmin is not None and cmax is not None
        else f"{_fmt(cmin)}+" if cmin is not None else f"up to {_fmt(cmax)}"  # type: ignore[arg-type]
    )
    if jmin is not None and cmax is not None and jmin > cmax:
        gap = jmin - cmax
        score = 0.6 if gap <= 1 else 0.35 if gap <= 2 else 0.1
        if gap >= 2:
            blockers.append(f"Asks for {job_txt}; your range is {cand_txt} years")
        return Component(score=score, note=f"Needs {job_txt}, above your {cand_txt}")
    if jmax is not None and cmin is not None and jmax < cmin:
        return Component(score=0.7, note=f"Targets {job_txt}, below your {cand_txt}")
    inside = (jmin is None or cmin is None or jmin >= cmin) and (jmin is None or cmax is None or jmin <= cmax)
    return Component(score=1.0 if inside else 0.85, note=f"{job_txt} fits your {cand_txt}")


# --- location / arrangement ---------------------------------------------------------


def _location(profile: CandidateProfile, req: JobRequirements, blockers: list[str]) -> Component:
    if not profile.locations:
        return Component(score=None)
    wants_remote = any("remote" in loc.lower() for loc in profile.locations)
    terms: set[str] = set()
    for loc in profile.locations:
        if "remote" not in loc.lower():
            terms.update(location_terms(loc))
    text = (req.location or "").lower()
    if terms and any(t in text for t in terms):
        return Component(score=1.0, note=f"In {req.location.split('/')[0].strip()}")  # type: ignore[union-attr]
    if req.remote_ok:
        scope = req.remote_scope
        if scope and not any(scope.lower() in loc.lower() for loc in profile.locations):
            return Component(score=0.4, note=f"Remote, but limited to {scope}")
        return Component(score=1.0 if wants_remote else 0.8, note="Remote")
    if not req.location:
        return Component(score=None)
    if wants_remote and not terms:
        blockers.append(f"Not remote; located in {req.location.split('/')[0].strip()}")
    else:
        blockers.append(f"Located in {req.location.split('/')[0].strip()}, outside your preferred locations")
    return Component(score=0.0, note="Outside your preferred locations")


def _arrangement(profile: CandidateProfile, req: JobRequirements, blockers: list[str]) -> Component:
    want = profile.work_arrangement
    have = req.work_arrangement or ("remote" if req.remote_ok else None)
    if want == "any" or have is None:
        return Component(score=None)
    if want == have:
        return Component(score=1.0, note=f"{have.capitalize()} as preferred")
    if "hybrid" in (want, have) or req.work_arrangement is None:
        return Component(score=0.5, note=f"{have.capitalize()}; you prefer {want}")
    blockers.append(f"{have.capitalize()} role; you prefer {want}")
    return Component(score=0.0, note=f"{have.capitalize()}; you prefer {want}")


# --- salary / education -------------------------------------------------------------


def _salary(profile: CandidateProfile, req: JobRequirements, blockers: list[str]) -> Component:
    sal = req.salary
    if not profile.min_salary or not profile.salary_currency or sal is None or not sal.currency:
        return Component(score=None)
    if sal.currency.upper() != profile.salary_currency.upper():
        return Component(score=None, note=f"Listed in {sal.currency}")
    target = profile.min_salary
    top = sal.max if sal.max is not None else sal.min
    if top is not None and top >= target:
        return Component(score=1.0, note=f"Up to {top:,.0f} {sal.currency} meets your minimum")
    if sal.max is None:  # only a lower bound that is below target: ceiling unknown
        return Component(score=0.6, note=f"From {sal.min:,.0f} {sal.currency}; upper bound unknown")
    ratio = sal.max / target
    if ratio < 0.8:
        blockers.append(f"Pays up to {sal.max:,.0f} {sal.currency}, below your {target:,} minimum")
    return Component(score=round(max(0.0, min(0.85, ratio - 0.15)), 3), note=f"Up to {sal.max:,.0f} {sal.currency}")


def education_level_of(text: str | None) -> str | None:
    if not text:
        return None
    found = [lvl for lvl, pat in _EDU_PATTERNS if re.search(pat, text, re.I)]
    return max(found, key=EDUCATION_LEVELS.index) if found else None


def _education_blocker(profile: CandidateProfile, req: JobRequirements, blockers: list[str]) -> None:
    mine = education_level_of(profile.education)
    if mine and req.education_level and EDUCATION_LEVELS.index(req.education_level) > EDUCATION_LEVELS.index(mine):
        blockers.append(f"Requires a {req.education_level} degree; your profile lists {mine}")


def _seniority_blocker(profile: CandidateProfile, req: JobRequirements, blockers: list[str]) -> None:
    """A stated senior title is a warning when no years are stated and the range is clearly junior."""
    if req.experience_years_min is not None or req.experience_years_max is not None:
        return
    cmax = profile.experience_max_years
    if req.seniority in {"senior", "lead", "staff", "principal"} and cmax is not None and cmax <= 3:
        blockers.append(f"{req.seniority.capitalize()}-level role; your range tops out at {_fmt(cmax)} years")


# --- overall ---------------------------------------------------------------------


def _label(score: int) -> Literal["strong", "good", "partial", "weak"]:
    return "strong" if score >= 75 else "good" if score >= 60 else "partial" if score >= 45 else "weak"


def _explain(
    label: str, comps: dict[str, Component], matched: list[str], missing: list[str], blockers: list[str]
) -> str:
    head = {"strong": "Strong match", "good": "Good match", "partial": "Partial match", "weak": "Weak match"}[label]
    reasons = []
    role = comps["role"]
    if role.score is not None and role.note:
        reasons.append(role.note[0].lower() + role.note[1:])
    if comps["skills"].note and comps["skills"].score is not None:
        extra = f" ({', '.join(matched[:4])})" if matched else ""
        reasons.append(comps["skills"].note + extra)
    elif matched:
        reasons.append(f"you have {', '.join(matched[:4])}")
    for key in ("experience", "location"):
        c = comps[key]
        if c.score is not None and c.score >= 0.8 and c.note:
            reasons.append(c.note[0].lower() + c.note[1:])
    parts = [f"{head}: " + "; ".join(reasons) + "." if reasons else f"{head}: little concrete data to compare."]
    if missing:
        parts.append(f"Missing: {', '.join(missing[:4])}.")
    if blockers:
        parts.append(f"Watch out: {blockers[0]}.")
    unknown = [k.replace("_", " ") for k, c in comps.items() if c.score is None]
    if unknown and len(unknown) >= 3:
        parts.append(f"Not enough data on {', '.join(unknown[:3])}.")
    return " ".join(parts)


def match_job(profile: CandidateProfile, title: str, req: JobRequirements) -> MatchResult:
    blockers: list[str] = []
    skills, matched, missing, missing_pref = _skills(profile, req)
    comps = {
        "skills": skills,
        "role": _role(profile, title),
        "experience": _experience(profile, req, blockers),
        "location": _location(profile, req, blockers),
        "salary": _salary(profile, req, blockers),
        "work_arrangement": _arrangement(profile, req, blockers),
    }
    _education_blocker(profile, req, blockers)
    _seniority_blocker(profile, req, blockers)

    total = sum(
        WEIGHTS[k] * (c.score if c.score is not None else NEUTRAL) for k, c in comps.items()
    )
    score = round(total * 100)
    label = _label(score)
    return MatchResult(
        score=score,
        label=label,
        components=comps,
        matched_skills=matched,
        missing_skills=missing,
        missing_preferred_skills=missing_pref,
        blockers=blockers,
        explanation=_explain(label, comps, matched, missing, blockers),
    )
