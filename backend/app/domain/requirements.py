"""Deterministic extraction of structured requirements from a stored job.

Rules:
- Only report what the job states: structured source fields first, then literal
  matches in the title/description. Anything not stated stays ``None`` / empty.
- Every extracted field records where it came from in ``provenance``.
- No LLM is involved; the extractor is a pure function of the job's own fields.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.domain.skills import canonical_skill, find_skills, is_known_skill, skill_key

EXTRACTOR_VERSION = 2

EDUCATION_LEVELS = ["high_school", "diploma", "bachelor", "master", "doctorate"]
Arrangement = Literal["remote", "hybrid", "onsite"]


class SalaryRange(BaseModel):
    """Annualised amounts in ``currency``; either bound may be unknown."""

    min: float | None = None
    max: float | None = None
    currency: str | None = None
    raw: str | None = None


class JobRequirements(BaseModel):
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    # Structured tags from the source that are not recognisable technologies
    # (e.g. "Wellness"). Usable as extra matches, never as missing skills.
    other_skills: list[str] = Field(default_factory=list)
    experience_years_min: float | None = None
    experience_years_max: float | None = None
    seniority: str | None = None
    education_level: str | None = None
    education_text: str | None = None
    work_arrangement: Arrangement | None = None
    remote_ok: bool = False
    remote_scope: str | None = None
    location: str | None = None
    salary: SalaryRange | None = None
    must_have: list[str] = Field(default_factory=list)
    nice_to_have: list[str] = Field(default_factory=list)
    provenance: dict[str, str] = Field(default_factory=dict)


# --- text cleaning -------------------------------------------------------------

_BLOCK_TAGS = re.compile(r"</?(?:p|div|br|li|ul|ol|h[1-6]|tr)\b[^>]*>", re.I)
_TAGS = re.compile(r"<[^>]+>")


def clean_text(raw: str | None) -> str:
    """Plain text with line breaks preserved; fixes the corrupted dashes seen in scraped text."""
    if not raw:
        return ""
    text = _BLOCK_TAGS.sub("\n", raw)
    text = html.unescape(_TAGS.sub(" ", text))
    text = re.sub(r"(?<=\d)\s*�\s*(?=\d)", "-", text)  # "2<fffd>5 years" -> "2-5 years"
    text = text.replace("�", "'").replace("’", "'")
    text = re.sub(r"[*#_`]+", "", text)
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


# --- sections ----------------------------------------------------------------

_MUST = [
    "minimum qualifications", "basic qualifications", "required qualifications", "qualifications",
    "requirements", "requirement", "required skills", "skills required", "must have", "must-haves",
    "what we're looking for", "what you'll need", "what you need", "what you bring", "who you are",
    "who we're looking for", "ideal candidate", "candidate profile", "skills and experience",
    "skills & experience", "your profile", "about you", "key skills", "technical skills",
    "primary skills", "eligibility", "you have", "you should have",
]
_NICE = [
    "nice to have", "nice-to-have", "preferred qualifications", "preferred skills", "preferred",
    "good to have", "bonus points", "bonus", "desirable", "desired skills", "plus points",
    "what would be a plus", "extra credit",
]
_WORK = [
    "key responsibilities", "responsibilities", "what you'll do", "what you will do", "role overview",
    "about the role", "the role", "job description", "role description", "your role", "overview",
    "day to day", "in this role",
]
_SKIP = [
    "about us", "about the company", "about the team", "who we are", "our mission", "benefits",
    "what we offer", "perks", "how to apply", "compensation", "why join us", "equal opportunity",
]
_KIND_OF: dict[str, str] = {
    **{h: "must" for h in _MUST},
    **{h: "nice" for h in _NICE},
    **{h: "work" for h in _WORK},
    **{h: "skip" for h in _SKIP},
}
_HEADING_RE = re.compile(
    r"(?<![A-Za-z])("
    + "|".join(sorted((re.escape(h) for h in _KIND_OF), key=len, reverse=True))
    + r")\s*:",
    re.I,
)
_NICE_MARKER = re.compile(
    r"\b(nice to have|nice-to-have|preferred|a plus|is a plus|are a plus|bonus|good to have|"
    r"desirable|an advantage|an asset|would be great)\b",
    re.I,
)
_BULLET_SPLIT = re.compile(r"\n|(?:^|\s)[•·▪●◦]\s*|\s\.\s-\s|(?<=[.;])\s+(?=[A-Z0-9])|^\s*[-*]\s+", re.M)


@dataclass
class _Item:
    text: str
    kind: str  # must | nice | work | other


def _items(section_text: str, kind: str) -> list[_Item]:
    out: list[_Item] = []
    for part in _BULLET_SPLIT.split(section_text):
        text = part.strip(" \t-*•.;:")
        if len(text) < 3:
            continue
        if "->" in text:  # taxonomy breadcrumbs like "Technology->OpenSystem->Python"
            continue
        if len(text) > 220:
            text = text[:219].rsplit(" ", 1)[0] + "…"
        item_kind = kind
        if kind in {"must", "work", "other"} and _NICE_MARKER.search(text):
            item_kind = "nice"
        out.append(_Item(text, item_kind))
    return out


def split_sections(text: str) -> list[_Item]:
    """Requirement-bearing sentences classified by their section heading."""
    matches = list(_HEADING_RE.finditer(text))
    items: list[_Item] = []
    if not matches:
        return _items(text, "other")
    items += _items(text[: matches[0].start()], "other")
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        kind = _KIND_OF[m.group(1).lower()]
        if kind != "skip":
            items += _items(text[m.end() : end], kind)
    return items


# --- field extractors ------------------------------------------------------------

_SENIORITY_TITLE = [
    ("principal", r"\bprincipal\b"),
    ("staff", r"\bstaff\b"),
    ("lead", r"\b(?:lead|team lead|tech lead)\b"),
    ("senior", r"\b(?:senior|sr)\b|\bsde[\s-]*(?:iii|3)\b|\b(?:engineer|developer)\s+(?:iii|3)\b"),
    ("mid", r"\bmid[\s-]?level\b|\bsde[\s-]*(?:ii|2)\b"),
    ("junior", r"\b(?:junior|jr|entry[\s-]level|fresher|graduate trainee)\b|\bsde[\s-]*(?:i|1)\b"),
    ("intern", r"\bintern(?:ship)?\b"),
]
_LEVEL_MAP = {
    "entry level": "junior",
    "mid-senior level": "mid-senior",
    "senior": "senior",
    "director": "director",
    "executive": "executive",
    "internship": "intern",
}


def _seniority(title: str, experience: Any) -> tuple[str | None, str]:
    low = title.lower()
    for name, pattern in _SENIORITY_TITLE:
        if re.search(pattern, low):
            return name, "title"
    if isinstance(experience, dict) and isinstance(experience.get("level"), str):
        mapped = _LEVEL_MAP.get(experience["level"].strip().lower())
        if mapped:
            return mapped, "structured"
    return None, ""


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*\+?\s*", value)
        return float(m.group(1)) if m else None
    return None


_RANGE_RE = re.compile(r"(\d{1,2})\s*(?:-|–|—|to)\s*(\d{1,2})\s*\+?\s*(?:years?|yrs?)\b", re.I)
_MIN_RE = re.compile(
    r"(?:at least\s+|minimum(?: of)?\s+)?(\d{1,2})\s*\+?\s*(?:years?|yrs?)\b(?:\s+of)?", re.I
)


def _years_from_text(text: str) -> tuple[float, float | None] | None:
    m = _RANGE_RE.search(text)
    if m:
        lo, hi = float(m.group(1)), float(m.group(2))
        if lo <= hi <= 40:
            return lo, hi
    m = _MIN_RE.search(text)
    if m and float(m.group(1)) <= 40:
        return float(m.group(1)), None
    return None


def _experience(
    job_exp: Any, title: str, items: list[_Item], text: str
) -> tuple[float | None, float | None, str]:
    if isinstance(job_exp, dict):
        lo = _num(job_exp.get("years_min", job_exp.get("minimum")))
        hi = _num(job_exp.get("years_max", job_exp.get("maximum")))
        if lo is not None or hi is not None:
            return lo, hi, "structured"
        if isinstance(job_exp.get("text"), str):
            found = _years_from_text(job_exp["text"])
            if found:
                return found[0], found[1], "structured"
    found = _years_from_text(title)
    if found:
        return found[0], found[1], "title"
    # Only sentences that talk about experience, outside "about us"-style sections.
    candidates = [i.text for i in items if i.kind in {"must", "other", "work"}]
    candidates += [ln for ln in text.splitlines() if re.match(r"\s*experience\b", ln, re.I)]
    for sentence in candidates:
        if not re.search(r"experience|exp\b", sentence, re.I):
            continue
        found = _years_from_text(sentence)
        if found:
            return found[0], found[1], "description"
    return None, None, ""


_EDU_PATTERNS = [
    ("doctorate", r"\bph\.?\s?d\b|\bdoctorate\b|\bdoctoral\b"),
    ("master", r"\bm\.?\s?tech\b|\bm\.?\s?sc\b|\bmaster'?s?\b|\bMBA\b|\bMCA\b"),
    (
        "bachelor",
        r"\bb\.?\s?tech\b|\bb\.?\s?sc\b|\bbachelor'?s?\b|\bundergraduate\b|\bB\.E\b|\bBCA\b"
        r"|(?-i:\bBE\b)(?=\s*[/(,]|\s+in\b)|\bB\.?Eng\b",
    ),
    ("diploma", r"\bdiploma\b"),
    ("high_school", r"\bhigh school\b|\bhsc\b|\bsecondary school\b"),
]


def _education(items: list[_Item], text: str) -> tuple[str | None, str | None]:
    sentences = [i.text for i in items if i.kind != "nice"] if items else [text]
    found: list[tuple[str, str]] = []
    for sentence in sentences:
        levels = [lvl for lvl, pat in _EDU_PATTERNS if re.search(pat, sentence, re.I)]
        if levels:
            # "Bachelor's or Master's" -> the minimum level that is accepted.
            found.append((min(levels, key=EDUCATION_LEVELS.index), sentence))
    if not found:
        return None, None
    return min(found, key=lambda f: EDUCATION_LEVELS.index(f[0]))


def _arrangement(
    structured: str | None, location: str | None, title: str, text: str
) -> tuple[Arrangement | None, bool, str | None, str]:
    def norm(value: str) -> Arrangement | None:
        low = value.lower()
        if "remote" in low or "work from home" in low:
            return "remote"
        if "hybrid" in low:
            return "hybrid"
        if any(k in low for k in ("office", "onsite", "on-site", "on site")):
            return "onsite"
        return None

    arrangement = norm(structured) if structured else None
    source = "structured" if arrangement else ""
    scope = None
    loc = location or ""
    remote_in_loc = bool(re.search(r"\bremote\b", loc, re.I)) or bool(re.search(r"\bremote\b", title, re.I))
    m = re.search(r"remote\s*\(([^)]+)\)", loc + " " + title, re.I)
    if m:
        scope = m.group(1).strip()
    if arrangement is None and not remote_in_loc:
        phrases = {
            "onsite": r"work from office|\bwfo\b|in[- ]office|on[- ]?site\b",
            "hybrid": r"\bhybrid\b",
            "remote": r"fully remote|100% remote|remote[- ]first|remote position|work from home|\bwfh\b",
        }
        hits = {k for k, p in phrases.items() if re.search(p, text, re.I)}
        if len(hits) == 1:
            arrangement, source = hits.pop(), "description"  # type: ignore[assignment]
    remote_ok = arrangement == "remote" or remote_in_loc
    if remote_in_loc and arrangement is None:
        source = source or "location"
    return arrangement, remote_ok, scope, source


# --- salary --------------------------------------------------------------------

_CURRENCY_SYMBOLS = {"₹": "INR", "$": "USD", "€": "EUR", "£": "GBP"}
_CURRENCY_CODE = re.compile(r"\b(INR|USD|EUR|GBP|CAD|AUD|SGD|AED)\b", re.I)
_AMOUNT = re.compile(
    r"(?P<sym>[₹$€£])?\s*(?P<num>\d[\d,]*(?:\.\d+)?)\s*(?P<suf>lpa|lakhs?|lacs?|crores?|cr|k|m|l)?(?![A-Za-z])",
    re.I,
)
_SUFFIX = {"k": 1e3, "m": 1e6, "l": 1e5, "lpa": 1e5, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5,
           "lacs": 1e5, "cr": 1e7, "crore": 1e7, "crores": 1e7}
_PERIOD_FACTOR = {"year": 1, "month": 12, "hour": 2080}
MIN_PLAUSIBLE_ANNUAL = 1000


def _period_of(text: str) -> str | None:
    low = text.lower()
    if re.search(r"/\s*(?:yr|year)|per year|annual|yearly|p\.a\.|\blpa\b", low):
        return "year"
    if re.search(r"/\s*(?:mo|month)|per month|monthly", low):
        return "month"
    if re.search(r"/\s*(?:hr|hour)|per hour|hourly", low):
        return "hour"
    return None


def _salary_from_raw(raw: str) -> SalaryRange | None:
    amounts = []
    for m in _AMOUNT.finditer(raw):
        if raw[m.end() : m.end() + 1] == "%":
            continue
        value = float(m.group("num").replace(",", ""))
        suffix = (m.group("suf") or "").lower()
        amounts.append((value * _SUFFIX.get(suffix, 1), bool(suffix), m.group("sym")))
    if not amounts:
        return None
    sym = next((a[2] for a in amounts if a[2]), None)
    code = _CURRENCY_CODE.search(raw)
    currency = code.group(1).upper() if code else _CURRENCY_SYMBOLS.get(sym or "")
    period = _period_of(raw) or ("year" if any(a[1] for a in amounts) else None)
    if period is None:
        return None
    factor = _PERIOD_FACTOR[period]
    values = [a[0] * factor for a in amounts[:2]]
    lo, hi = (values[0], values[1]) if len(values) > 1 else (values[0], None)
    if hi is not None and hi < lo:
        lo, hi = hi, lo
    if max(lo, hi or 0) < MIN_PLAUSIBLE_ANNUAL:
        return None
    return SalaryRange(min=lo, max=hi, currency=currency, raw=raw)


def _salary_from_fields(salary: dict[str, Any]) -> SalaryRange | None:
    lo = _num(salary.get("min", salary.get("minimum")))
    hi = _num(salary.get("max", salary.get("maximum")))
    lo = lo if lo and lo > 0 else None
    hi = hi if hi and hi > 0 else None
    if lo is None and hi is None:
        return None
    unit = str(salary.get("unit") or salary.get("period") or "year").lower()
    period = "hour" if "hour" in unit else "month" if "month" in unit else "year"
    factor = _PERIOD_FACTOR[period]
    lo = lo * factor if lo else None
    hi = hi * factor if hi else None
    if max(lo or 0, hi or 0) < MIN_PLAUSIBLE_ANNUAL:
        return None  # e.g. min=max=1 from a mis-parsed "1M"
    currency = salary.get("currency")
    return SalaryRange(
        min=lo,
        max=hi,
        currency=str(currency).upper() if isinstance(currency, str) and currency else None,
        raw=salary.get("raw") if isinstance(salary.get("raw"), str) else None,
    )


def parse_salary(salary: Any) -> SalaryRange | None:
    if not isinstance(salary, dict):
        return None
    raw = salary.get("raw")
    from_raw = _salary_from_raw(raw) if isinstance(raw, str) else None
    from_fields = _salary_from_fields(salary)
    chosen = from_raw or from_fields
    if chosen and from_raw and from_fields and not from_raw.currency:
        chosen.currency = from_fields.currency
    return chosen


# --- top level -----------------------------------------------------------------


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out = []
    for v in values:
        key = skill_key(v) or v.lower()
        if key not in seen:
            seen.add(key)
            out.append(v)
    return out


def extract_requirements(
    *,
    title: str,
    description: str | None,
    location: str | None,
    work_arrangement: str | None,
    salary: Any,
    experience: Any,
    skills: Any,
) -> JobRequirements:
    text = clean_text(description)
    items = split_sections(text)
    prov: dict[str, str] = {}

    # Skills: structured list + literal vocabulary hits in the description.
    in_required_text: list[str] = []
    in_nice_text: list[str] = []
    for item in items:
        (in_nice_text if item.kind == "nice" else in_required_text).extend(find_skills(item.text))
    structured = [s for s in skills if isinstance(s, str) and s.strip()] if isinstance(skills, list) else []
    known_structured, other = [], []
    for s_ in structured:
        hits = find_skills(s_)
        if is_known_skill(s_):
            known_structured.append(canonical_skill(s_))
        elif len(hits) == 1:  # e.g. "Python Development" -> Python
            known_structured.append(hits[0])
        else:
            other.append(canonical_skill(s_))
    required_set = {skill_key(x) for x in in_required_text}
    nice_set = {skill_key(x) for x in in_nice_text}
    required = [x for x in known_structured if skill_key(x) in required_set or skill_key(x) not in nice_set]
    required += in_required_text
    required += find_skills(title)  # the title states the core technology ("Python Developer")
    preferred = [x for x in in_nice_text if skill_key(x) not in {skill_key(r) for r in required}]
    required, preferred = _dedupe(required), _dedupe(preferred)
    if required or preferred:
        prov["skills"] = "structured+description" if structured and (in_required_text or in_nice_text) else (
            "structured" if structured else "description"
        )

    lo, hi, src = _experience(experience, title, items, text)
    if src:
        prov["experience"] = src
    seniority, src = _seniority(title, experience)
    if src:
        prov["seniority"] = src
    edu_level, edu_text = _education(items, text)
    if edu_level:
        prov["education"] = "description"
    arrangement, remote_ok, scope, src = _arrangement(work_arrangement, location, title, text)
    if src:
        prov["work_arrangement"] = src
    parsed_salary = parse_salary(salary)
    if parsed_salary:
        prov["salary"] = "structured"
    if location:
        prov["location"] = "structured"

    return JobRequirements(
        required_skills=required,
        preferred_skills=preferred,
        other_skills=_dedupe(other),
        experience_years_min=lo,
        experience_years_max=hi,
        seniority=seniority,
        education_level=edu_level,
        education_text=edu_text,
        work_arrangement=arrangement,
        remote_ok=remote_ok,
        remote_scope=scope,
        location=location,
        salary=parsed_salary,
        must_have=_dedupe([i.text for i in items if i.kind == "must"])[:8],
        nice_to_have=_dedupe([i.text for i in items if i.kind == "nice"])[:6],
        provenance=prov,
    )
