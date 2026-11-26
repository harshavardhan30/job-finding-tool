"""Location spelling helpers shared by job search and matching."""

# Searching one spelling should find the other.
LOCATION_SYNONYMS = (
    {"bengaluru", "bangalore"},
    {"mumbai", "bombay"},
    {"gurugram", "gurgaon"},
    {"new york", "nyc", "new york city"},
    {"san francisco", "sf", "bay area"},
    {"chennai", "madras"},
    {"kolkata", "calcutta"},
)


def location_terms(location: str) -> list[str]:
    """Lowercase city terms (with synonyms) to look for inside a stored location string."""
    city = location.split(",")[0].strip().lower()
    if not city:
        return []
    for group in LOCATION_SYNONYMS:
        if city in group:
            return sorted(group)
    return [city]
