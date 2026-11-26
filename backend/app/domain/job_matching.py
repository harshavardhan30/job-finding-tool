"""
Deterministic normalization + comparison helpers for cross-source job matching.

Pure functions, no I/O. Every function is conservative: when information is missing
or ambiguous it returns None / False rather than guessing, so two listings are only
linked when the evidence supports it.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit

# --------------------------------------------------------------------------- text


def _fold(value: str) -> str:
    """Lowercase, strip accents, '&' -> 'and', drop punctuation, collapse spaces."""
    text = unicodedata.normalize("NFKD", value)
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    text = text.replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return text.strip()


# ----------------------------------------------------------------------------- URL

_TRACKING_PARAMS = frozenset(
    {
        "gclid", "fbclid", "msclkid", "mc_cid", "mc_eid", "ref", "referrer", "refid",
        "source", "src", "trk", "trkinfo", "trackingid", "tracking", "lever-source",
        "lever-origin", "gh_src", "ccuid", "from", "campaign", "cid", "sid", "mkt_tok",
        "_hsenc", "_hsmi", "utm", "fromsearch", "eboost", "ebooster",
    }
)
_LINKEDIN_JOB_RE = re.compile(r"/jobs/view/(?:[^/?#]*-)?(\d{5,})")
_NAUKRI_JOB_RE = re.compile(r"/job-listings-[^/?#]*?-(\d{9,})")
_INDEED_HOST_RE = re.compile(r"(^|\.)indeed\.[a-z.]+$")
_INDEED_PATHS = ("/viewjob", "/rc/clk", "/pagead/clk", "/jobs", "/m/viewjob")


def canonicalize_url(url: str | None) -> str | None:
    """
    Canonical comparison form of a job URL, or None when it cannot identify one job
    (empty, non-http, or a bare homepage).
    """
    if not url or not url.strip():
        return None
    raw = url.strip()
    if "://" not in raw:
        raw = "https://" + raw.lstrip("/")
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if parts.scheme.lower() not in {"http", "https"} or not host:
        return None
    if host.startswith("www."):
        host = host[4:]

    query = parse_qsl(parts.query, keep_blank_values=False)
    qmap = {k.lower(): v for k, v in query}

    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        match = _LINKEDIN_JOB_RE.search(parts.path)
        job_id = match.group(1) if match else qmap.get("currentjobid")
        if job_id and job_id.isdigit():
            return f"linkedin.com/jobs/view/{job_id}"

    if _INDEED_HOST_RE.search(host):
        job_key = qmap.get("jk") or qmap.get("vjk")
        if job_key and parts.path.rstrip("/").lower() in _INDEED_PATHS:
            return f"indeed.com/viewjob?jk={job_key.lower()}"

    if host == "naukri.com" or host.endswith(".naukri.com"):
        match = _NAUKRI_JOB_RE.search(parts.path)
        if match:
            return f"naukri.com/job-listings/{match.group(1)}"

    path = re.sub(r"/{2,}", "/", parts.path)
    if path.lower().endswith(("/index.html", "/index.htm")):
        path = path[: path.rfind("/")]
    path = path.rstrip("/")

    kept = sorted(
        (k, v)
        for k, v in query
        if k.lower() not in _TRACKING_PARAMS and not k.lower().startswith("utm_")
    )
    if not path and not kept:
        return None  # bare homepage: identifies nothing

    port = f":{parts.port}" if parts.port and parts.port not in (80, 443) else ""
    canonical = f"{host}{port}{path}"
    if kept:
        canonical += "?" + urlencode(kept)
    return canonical


# --------------------------------------------------------------------------- company

_LEGAL_SUFFIXES = frozenset(
    {
        "inc", "incorporated", "llc", "ltd", "limited", "corp", "corporation", "co",
        "company", "gmbh", "ag", "plc", "pvt", "private", "pte", "lp", "llp", "bv",
    }
)


def normalize_company(name: str | None) -> str | None:
    if not name:
        return None
    words = _fold(name).split()
    if words and words[0] == "the" and len(words) > 1:
        words = words[1:]
    if len(words) > 2 and words[-2:] == ["s", "a"]:  # "S.A."
        words = words[:-2]
    while len(words) > 1 and words[-1] in _LEGAL_SUFFIXES:
        words.pop()
    return " ".join(words) or None


# ----------------------------------------------------------------------------- title

_BRACKET_RE = re.compile(r"[\(\[]([^\)\]]*)[\)\]]")
_GENDER_RE = re.compile(r"\b[mfwdx]\s*/\s*[mfwdx](?:\s*/\s*[mfwdx])?\b", re.IGNORECASE)
_TRAILING_WORKPLACE_RE = re.compile(
    r"\s+[-–|,:]\s*(?:remote|hybrid|on-?site)\s*$", re.IGNORECASE
)
_NOISE_WORDS = frozenset(
    {
        "remote", "hybrid", "on", "site", "onsite", "office", "full", "time", "fulltime",
        "part", "parttime", "contract", "permanent", "temporary", "all", "genders",
        "gender", "m", "f", "w", "d", "x", "gn", "or", "and",
    }
)
_TITLE_TOKEN_MAP = {"sr": "senior", "jr": "junior", "ii": "2", "iii": "3", "iv": "4"}
_TITLE_JOINS = (
    (re.compile(r"\bfront end\b"), "frontend"),
    (re.compile(r"\bback end\b"), "backend"),
    (re.compile(r"\bfull stack\b"), "fullstack"),
    (re.compile(r"\bdev ops\b"), "devops"),
)


def normalize_title(title: str | None, company: str | None = None) -> str | None:
    if not title:
        return None

    def _drop_noise(match: re.Match[str]) -> str:
        inner = _fold(match.group(1)).split()
        if inner and all(w in _NOISE_WORDS for w in inner):
            return " "
        return match.group(0)

    text = _BRACKET_RE.sub(_drop_noise, title)
    text = _TRAILING_WORKPLACE_RE.sub("", text)
    text = _GENDER_RE.sub(" ", text)
    folded = _fold(text)
    for pattern, repl in _TITLE_JOINS:
        folded = pattern.sub(repl, folded)
    words = [_TITLE_TOKEN_MAP.get(w, w) for w in folded.split()]

    # "Software Engineer - Acme" / "Software Engineer at Acme": drop the company tail.
    company_key = normalize_company(company)
    if company_key:
        tail = company_key.split()
        trimmed = list(words)
        while len(trimmed) > 1 and trimmed[-1] in _LEGAL_SUFFIXES:
            trimmed.pop()
        if len(trimmed) > len(tail) and trimmed[-len(tail):] == tail:
            words = trimmed[: -len(tail)]
            if words and words[-1] == "at" and len(words) > 1:
                words.pop()
    return " ".join(words) or None


# -------------------------------------------------------------------------- location

_US_STATES = {
    "alabama": "al", "alaska": "ak", "arizona": "az", "arkansas": "ar", "california": "ca",
    "colorado": "co", "connecticut": "ct", "delaware": "de", "florida": "fl", "georgia": "ga",
    "hawaii": "hi", "idaho": "id", "illinois": "il", "indiana": "in", "iowa": "ia",
    "kansas": "ks", "kentucky": "ky", "louisiana": "la", "maine": "me", "maryland": "md",
    "massachusetts": "ma", "michigan": "mi", "minnesota": "mn", "mississippi": "ms",
    "missouri": "mo", "montana": "mt", "nebraska": "ne", "nevada": "nv", "new hampshire": "nh",
    "new jersey": "nj", "new mexico": "nm", "new york": "ny", "north carolina": "nc",
    "north dakota": "nd", "ohio": "oh", "oklahoma": "ok", "oregon": "or", "pennsylvania": "pa",
    "rhode island": "ri", "south carolina": "sc", "south dakota": "sd", "tennessee": "tn",
    "texas": "tx", "utah": "ut", "vermont": "vt", "virginia": "va", "washington": "wa",
    "west virginia": "wv", "wisconsin": "wi", "wyoming": "wy",
}
_US_STATE_ABBR = {abbr: name for name, abbr in _US_STATES.items()}
_OTHER_REGIONS = frozenset(
    {
        # India
        "andhra pradesh", "assam", "bihar", "chhattisgarh", "delhi", "goa", "gujarat",
        "haryana", "himachal pradesh", "jharkhand", "karnataka", "kerala", "madhya pradesh",
        "maharashtra", "odisha", "punjab", "rajasthan", "tamil nadu", "telangana",
        "uttar pradesh", "uttarakhand", "west bengal",
        # Canada
        "ontario", "quebec", "british columbia", "alberta", "manitoba", "nova scotia",
        # UK
        "england", "scotland", "wales", "northern ireland",
    }
)
_REGION_ABBR = {"ka": "karnataka", "mh": "maharashtra", "tn": "tamil nadu", "ts": "telangana",
                "hr": "haryana", "up": "uttar pradesh", "gj": "gujarat", "wb": "west bengal",
                "on": "ontario", "bc": "british columbia", "qc": "quebec", "ab": "alberta"}
_COUNTRIES = frozenset(
    {
        "united states", "united kingdom", "india", "canada", "germany", "france", "spain",
        "italy", "netherlands", "sweden", "norway", "denmark", "finland", "ireland",
        "poland", "portugal", "switzerland", "austria", "belgium", "australia",
        "new zealand", "singapore", "united arab emirates", "israel", "japan", "south korea",
        "china", "hong kong", "brazil", "mexico", "argentina", "chile", "colombia",
        "south africa", "nigeria", "kenya", "egypt", "romania", "czech republic", "ukraine",
        "turkey", "philippines", "indonesia", "vietnam", "thailand", "malaysia", "greece",
        "hungary", "bulgaria", "serbia", "croatia", "estonia", "lithuania", "latvia",
        "pakistan", "bangladesh", "sri lanka", "saudi arabia", "qatar",
    }
)
_COUNTRY_ALIASES = {
    "us": "united states", "usa": "united states", "u s": "united states",
    "u s a": "united states", "united states of america": "united states",
    "america": "united states", "uk": "united kingdom", "gb": "united kingdom",
    "great britain": "united kingdom", "au": "australia", "nz": "new zealand",
    "sg": "singapore", "ae": "united arab emirates", "uae": "united arab emirates",
    "ie": "ireland", "fr": "france", "es": "spain", "it": "italy", "nl": "netherlands",
    "se": "sweden", "br": "brazil", "mx": "mexico", "pl": "poland", "pt": "portugal",
    "jp": "japan", "kr": "south korea", "cn": "china", "hk": "hong kong",
    "za": "south africa", "il": "israel", "deutschland": "germany", "espana": "spain",
    "czechia": "czech republic", "holland": "netherlands",
}
_CITY_ALIASES = {
    "nyc": "new york", "new york city": "new york", "sf": "san francisco",
    "san francisco bay area": "san francisco", "bangalore": "bengaluru",
    "bombay": "mumbai", "gurgaon": "gurugram", "calcutta": "kolkata", "madras": "chennai",
    "poona": "pune", "washington dc": "washington dc", "washington d c": "washington dc",
    "dc": "washington dc", "bengalooru": "bengaluru", "bay area": "san francisco",
    "sf bay area": "san francisco",
}
_WORKPLACE_RE = re.compile(
    r"\b(remote|hybrid|on site|onsite|in office|office based|work from home|wfh)\b"
)
_AREA_RES = (
    re.compile(r"^greater (.+?)(?: metropolitan| metro)? area$"),
    re.compile(r"^(.+?) (?:metropolitan|metro) area$"),
    re.compile(r"^(.+?) area$"),
)
_GENERIC_BROAD = frozenset(
    {"anywhere", "worldwide", "global", "europe", "emea", "apac", "latam", "north america",
     "asia", "international"}
)


def _alias_segment(seg: str) -> str:
    if seg in _CITY_ALIASES:
        return _CITY_ALIASES[seg]
    for pattern in _AREA_RES:
        match = pattern.match(seg)
        if match:
            seg = match.group(1)
            break
    if seg in _CITY_ALIASES:
        return _CITY_ALIASES[seg]
    if seg in _COUNTRY_ALIASES:
        return _COUNTRY_ALIASES[seg]
    if seg in _REGION_ABBR:
        return _REGION_ABBR[seg]
    if seg in _US_STATE_ABBR:
        return _US_STATE_ABBR[seg]
    return seg


def _is_region(token: str) -> bool:
    return token in _US_STATES or token in _OTHER_REGIONS


@dataclass(frozen=True)
class Place:
    remote: bool
    primary: str | None
    tokens: frozenset[str]  # every normalized segment (remote: the scope)

    @property
    def localities(self) -> frozenset[str]:
        """Segments that name a city/town, i.e. not a region or country."""
        if self.remote:
            return frozenset()
        return frozenset(
            t for i, t in enumerate(self._ordered)
            if i == 0 or not (_is_region(t) or t in _COUNTRIES)
        )

    _ordered: tuple[str, ...] = ()

    @property
    def countries(self) -> frozenset[str]:
        return frozenset(t for t in self.tokens if t in _COUNTRIES)

    @property
    def regions(self) -> frozenset[str]:
        return frozenset(
            t for i, t in enumerate(self._ordered) if i > 0 and _is_region(t)
        )

    @property
    def is_broad(self) -> bool:
        p = self.primary
        if p is None or p == "new york":  # 'New York' means the city far more often
            return False
        return p in _COUNTRIES or _is_region(p) or p in _GENERIC_BROAD


def _parse_place(text: str) -> Place | None:
    folded = unicodedata.normalize("NFKD", text)
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch)).lower()
    folded = folded.replace("&", " and ")
    folded = re.sub(r"\s+-\s+|\s+–\s+", ", ", folded)
    folded = re.sub(r"[()\[\]]", ",", folded)
    folded = re.sub(r"[^a-z0-9,]+", " ", folded)

    remote = bool(re.search(r"\bremote\b|\bwork from home\b|\bwfh\b", folded))
    segments: list[str] = []
    for raw_seg in folded.split(","):
        seg = _WORKPLACE_RE.sub(" ", raw_seg)
        seg = re.sub(r"\s+", " ", seg).strip()
        if seg:
            segments.append(_alias_segment(seg))
    ordered = tuple(dict.fromkeys(segments))
    if not ordered and not remote:
        return None
    if remote:
        return Place(True, None, frozenset(ordered), ordered)
    return Place(False, ordered[0], frozenset(ordered), ordered)


@dataclass(frozen=True)
class ParsedLocation:
    places: tuple[Place, ...]


def parse_location(location: str | None) -> ParsedLocation | None:
    """Parse a free-text location; None when it holds no usable place information."""
    if not location or not location.strip():
        return None
    places = []
    for chunk in re.split(r"\s/\s|/(?=\s*[A-Za-z])|;|\||\n", location):
        place = _parse_place(chunk)
        if place is not None:
            places.append(place)
    return ParsedLocation(tuple(places)) if places else None


def _places_compatible(a: Place, b: Place) -> bool:
    if a.remote or b.remote:
        return a.remote and b.remote and a.tokens == b.tokens
    if a.is_broad or b.is_broad:
        return a.tokens == b.tokens  # 'India' only equals 'India', never a city in it
    if a.primary not in b.localities and b.primary not in a.localities:
        return False
    if a.countries and b.countries and a.countries.isdisjoint(b.countries):
        return False  # Birmingham, UK vs Birmingham, US
    if a.regions and b.regions and a.regions.isdisjoint(b.regions):
        return False
    return True


def locations_compatible(a: ParsedLocation, b: ParsedLocation) -> bool:
    """True when any listed place of `a` is the same place as any listed place of `b`."""
    return any(_places_compatible(pa, pb) for pa in a.places for pb in b.places)
