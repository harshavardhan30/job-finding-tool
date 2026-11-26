"""Skill vocabulary, aliases and normalization (deterministic, no LLM)."""

from __future__ import annotations

import re

# canonical display name -> alternative spellings (all compared via skill_key)
_ALIASES: dict[str, tuple[str, ...]] = {
    "JavaScript": ("js", "java script", "ecmascript"),
    "TypeScript": ("ts",),
    "Node.js": ("node", "nodejs", "node js"),
    "React": ("reactjs", "react js", "react.js"),
    "Next.js": ("nextjs", "next js"),
    "Vue.js": ("vue", "vuejs"),
    "Angular": ("angularjs", "angular js"),
    "PostgreSQL": ("postgres", "psql", "postgre sql"),
    "MySQL": ("my sql",),
    "MongoDB": ("mongo", "mongo db"),
    "SQL Server": ("mssql", "ms sql"),
    "Elasticsearch": ("elastic search", "opensearch"),
    "FastAPI": ("fast api",),
    "Django": ("django rest framework", "drf"),
    "Kubernetes": ("k8s", "k8"),
    "Amazon Web Services": ("aws",),
    "Google Cloud": ("gcp", "google cloud platform"),
    "Microsoft Azure": ("azure", "azure cloud"),
    "CI/CD": ("cicd", "ci cd", "continuous integration", "continuous delivery"),
    "REST API": ("rest", "restful", "rest apis", "restful api", "restful apis", "rest api development"),
    "GraphQL": ("graph ql",),
    "Machine Learning": ("ml",),
    "Deep Learning": ("dl",),
    "Natural Language Processing": ("nlp",),
    "Generative AI": ("genai", "gen ai", "llm", "llms", "large language models"),
    "C#": ("csharp", "c sharp"),
    ".NET": ("dotnet", "dot net", ".net core", "asp.net", "asp.net core", "net core"),
    "C++": ("cpp",),
    "Go": ("golang",),
    "Spring Boot": ("springboot", "spring"),
    "Microservices": ("micro services", "microservice"),
    "Distributed Systems": ("distributed system", "distributed computing"),
    "Terraform": ("iac", "infrastructure as code"),
    "Pandas": (),
    "NumPy": (),
    "Python": (),
    "Java": (),
    "SQL": (),
    "Docker": ("containers", "containerization", "containerized"),
    "Redis": (),
    "Kafka": ("apache kafka",),
    "RabbitMQ": ("rabbit mq", "rabitmq"),
    "Celery": (),
    "Flask": (),
    "Git": ("github", "gitlab", "version control"),
    "Linux": ("unix",),
    "Spark": ("apache spark", "pyspark"),
    "Airflow": ("apache airflow",),
    "Hadoop": (),
    "Snowflake": (),
    "dbt": (),
    "Tableau": (),
    "Power BI": ("powerbi",),
    "Ruby": (),
    "Ruby on Rails": ("rails",),
    "PHP": (),
    "Laravel": (),
    "Rust": (),
    "Scala": (),
    "Kotlin": (),
    "Swift": (),
    "HTML": ("html5",),
    "CSS": ("css3",),
    "Tailwind CSS": ("tailwind",),
    "Redux": (),
    "Selenium": (),
    "Pytest": (),
    "Jenkins": (),
    "Ansible": (),
    "Prometheus": (),
    "Grafana": (),
    "gRPC": (),
    "WebSockets": ("websocket", "web sockets"),
    "Serverless": ("lambda", "aws lambda"),
    "DynamoDB": (),
    "Cassandra": (),
    "OpenAI": (),
    "LangChain": (),
    "TensorFlow": (),
    "PyTorch": (),
    "Scikit-learn": ("sklearn", "scikit learn"),
    "Agile": ("scrum",),
    "System Design": ("system architecture", "software architecture"),
    "Data Structures": ("data structures and algorithms", "dsa", "algorithms"),
    "Object-Oriented Programming": ("oop", "oops", "object oriented", "object oriented programming"),
}

_NON_ALNUM = re.compile(r"[^a-z0-9+#]+")


def skill_key(text: str) -> str:
    """Comparison key: lowercase, punctuation/spacing removed ('Node.js' == 'node js' == 'nodejs')."""
    return _NON_ALNUM.sub("", text.lower())


_KEY_TO_CANONICAL: dict[str, str] = {}
for _canonical, _alts in _ALIASES.items():
    _KEY_TO_CANONICAL[skill_key(_canonical)] = _canonical
    for _alt in _alts:
        _KEY_TO_CANONICAL.setdefault(skill_key(_alt), _canonical)

# Short / ambiguous names are only recognised in prose with these stricter patterns.
_STRICT = {"Go", "Git", "Spark"}
# Common English words / names: only match with exact capitalisation.
_CASE_SENSITIVE = {"SQL", "Java", "Rust", "Swift"}


def canonical_skill(text: str) -> str:
    """Canonical display name for a known skill, else the cleaned original text."""
    cleaned = " ".join(text.split()).strip(" .,;:-")
    return _KEY_TO_CANONICAL.get(skill_key(cleaned), cleaned)


def is_known_skill(text: str) -> bool:
    return skill_key(text) in _KEY_TO_CANONICAL


def same_skill(a: str, b: str) -> bool:
    return skill_key(canonical_skill(a)) == skill_key(canonical_skill(b))


# Ordinary English words that are also skill aliases; fine for structured lists, wrong for prose.
_PROSE_EXCLUDED = {"rest", "spring", "scrum", "containers", "dl", "ml"}


def _term_pattern(term: str) -> str:
    # Spaces/dots/hyphens inside a term are interchangeable ("Node.js", "node js", "node-js").
    parts = [re.escape(p) for p in re.split(r"[\s.\-]+", term) if p]
    body = r"[\s.\-]?".join(parts) if len(parts) > 1 else parts[0]
    return rf"(?<![A-Za-z0-9+#]){body}(?![A-Za-z0-9]|\+\+|#)"


def _build_prose_patterns() -> list[tuple[str, re.Pattern[str]]]:
    patterns: list[tuple[str, re.Pattern[str]]] = []
    for canonical, alts in _ALIASES.items():
        if canonical in _STRICT:
            continue
        terms = {canonical, *alts}
        # Single-letter / two-letter aliases ("js", "ts", "ml", "dl", "k8") are too noisy in prose.
        terms = {t for t in terms if len(skill_key(t)) > 2 or t == canonical}
        terms -= _PROSE_EXCLUDED
        alternation = "|".join(sorted((_term_pattern(t) for t in terms), key=len, reverse=True))
        flags = 0 if canonical in _CASE_SENSITIVE else re.IGNORECASE
        patterns.append((canonical, re.compile(alternation, flags)))
    return patterns


_PROSE_PATTERNS = _build_prose_patterns()
_GO_PATTERN = re.compile(r"\bGolang\b|\bGo\b(?=\s*[,/)]|\s+(?:and|or)\s+[A-Z]|\s+(?:programming|language|developer))")
_GIT_PATTERN = re.compile(r"\b(?:Git|GitHub|GitLab)\b")
_SPARK_PATTERN = re.compile(r"\b(?:Apache Spark|PySpark|Spark)\b(?=\s*[,/)]|\s+(?:and|or|SQL|Streaming|jobs?))")


def find_skills(text: str) -> list[str]:
    """Known skills literally mentioned in free text, in order of first appearance."""
    hits: list[tuple[int, str]] = []
    for canonical, pattern in _PROSE_PATTERNS:
        match = pattern.search(text)
        if match:
            hits.append((match.start(), canonical))
    for canonical, pattern in (("Go", _GO_PATTERN), ("Git", _GIT_PATTERN), ("Spark", _SPARK_PATTERN)):
        match = pattern.search(text)
        if match:
            hits.append((match.start(), canonical))
    hits.sort()
    return [name for _, name in hits]
