"""Match explicit employer geography without assuming remote means worldwide."""

import re

ALIASES = {
    "bangalore": "bengaluru", "bombay": "mumbai", "gurgaon": "gurugram",
    "new delhi": "delhi", "delhi ncr": "delhi", "delhi": "delhi",
    "united states of america": "united states", "usa": "united states", "us": "united states",
    "u s": "united states", "u s a": "united states", "uk": "united kingdom",
    "great britain": "united kingdom", "uae": "united arab emirates",
    "world wide": "worldwide", "global": "worldwide", "anywhere": "worldwide",
    "anywhere in the world": "worldwide",
}
CITIES = {
    **dict.fromkeys(("chennai", "bengaluru", "hyderabad", "pune", "mumbai", "delhi",
                     "gurugram", "noida", "kolkata", "kochi", "ahmedabad"), "india"),
    **dict.fromkeys(("new york", "new york city", "nyc", "san francisco", "seattle", "austin",
                     "chicago", "boston", "los angeles", "washington dc", "miami", "philadelphia",
                     "pittsburgh", "raleigh", "denver", "atlanta", "dallas", "houston", "phoenix",
                     "portland", "minneapolis", "detroit", "charlotte", "san diego", "san jose"),
                    "united states"),
}
COUNTRIES = {
    "india", "united states", "united kingdom", "canada", "australia", "germany", "singapore",
    "united arab emirates", "ireland", "republic of ireland", "netherlands", "new zealand",
    "spain", "sweden", "france", "poland", "portugal", "italy", "japan", "brazil", "mexico",
    "south korea", "israel", "switzerland", "denmark", "norway", "finland", "austria", "belgium",
}
MODE = re.compile(r"\b(remote|hybrid|on[- ]?site)\b", re.I)
ONLY_LOCK = re.compile(r"\bonly\b", re.I)
EXCLUSIONS = re.compile(r"\b(except|excluding|exclude|excluded|not eligible|outside)\b")
AMBIGUOUS = {"apac", "emea", "americas", "asia", "europe", "north america", "flexible",
             "multiple locations", "various locations", "not specified", "unspecified", "only"}
REGION_COUNTRIES = {
    "europe": {"germany", "united kingdom", "ireland", "republic of ireland", "netherlands", "spain",
               "sweden", "france", "poland", "portugal", "italy", "switzerland", "denmark", "norway",
               "finland", "austria", "belgium"},
    "eu": {"germany", "ireland", "republic of ireland", "netherlands", "spain", "sweden", "france",
           "poland", "portugal", "italy", "denmark", "norway", "finland", "austria", "belgium"},
    "north america": {"united states", "canada", "mexico"},
    "americas": {"united states", "canada", "mexico", "brazil"},
    "latam": {"mexico", "brazil"},
    "latin america": {"mexico", "brazil"},
    "apac": {"india", "singapore", "australia", "new zealand", "japan", "south korea"},
    "asia": {"india", "singapore", "japan", "south korea"},
}
EMEA_COUNTRIES = REGION_COUNTRIES["europe"] | {"united arab emirates", "israel"}
ANYWHERE_REMOTE = {"remote", "anywhere", "worldwide", "global", "remote anywhere",
                   "remote any location", "any location"}
TITLE_REGION_RE = re.compile(
    r"(?:^|[\s,(\[/\-–—])(?:(EMEA|LATAM|APAC|EU|UK|USA|US)|"
    r"(Europe|North America|Americas|United States|United Kingdom|Canada|Australia|Germany|France|Poland|Ireland|Netherlands|Spain|India))(?=$|[\s,)\]/\-–—])"
)
HQ_REMOTE_RE = re.compile(r"^Headquarters:\s*([^\n]+)", re.IGNORECASE | re.MULTILINE)
RESIDENCY_LOCK_RE = re.compile(
    r"(?:must\s+(?:permanently\s+|currently\s+)?reside\s+in|"
    r"(?:candidates|applicants|you)\s+must\s+be\s+(?:located|based|living|residing)\s+in|"
    r"(?:only\s+open|restricted)\s+to\s+(?:candidates|applicants|residents)\s+(?:in|of)|"
    r"open\s+to\s+residents\s+of)\s+([^\n.;]{2,60})",
    re.IGNORECASE,
)


def is_anywhere_remote(value: str) -> bool:
    clean = " ".join(re.findall(r"[^\W_]+", (value or "").casefold()))
    return clean in ANYWHERE_REMOTE


def location_key(value):
    value = MODE.sub("", value.casefold())
    value = " ".join(re.findall(r"[^\W_]+", value))
    value = re.sub(r"^(?:based in|within|across|in) ", "", value)
    value = re.sub(r" (?:only|based)$", "", value)
    for alias in sorted(ALIASES, key=len, reverse=True):
        value = re.sub(rf"(?<!\w){re.escape(alias)}(?!\w)", ALIASES[alias], value)
    return value


def includes(text, place):
    return bool(place) and f" {place} " in f" {text} "


def countries_of(place):
    explicit = {name for name in COUNTRIES if includes(place, name)}
    return explicit or {name for city, name in CITIES.items() if includes(place, city)}


def regional_countries_of(raw_value, place):
    countries = countries_of(place)
    if countries:
        return countries
    for region, members in REGION_COUNTRIES.items():
        if includes(place, region):
            return members
    if ONLY_LOCK.search(raw_value or "") and includes(place, "emea"):
        return EMEA_COUNTRIES
    return set()


def _countries_in_span(raw_span: str) -> set[str]:
    place = location_key(raw_span or "")
    if not place:
        return set()
    countries = regional_countries_of(raw_span, place)
    if countries:
        return countries
    if includes(place, "emea"):
        return EMEA_COUNTRIES
    return set()


def title_or_desc_restricted_countries(title: str = "", description: str = "") -> set[str]:
    locked: set[str] = set()
    for m in TITLE_REGION_RE.finditer(title or ""):
        token = (m.group(1) or m.group(2) or "").strip()
        locked.update(_countries_in_span(token))
    head = (description or "")[:2500]
    for m in HQ_REMOTE_RE.finditer(head):
        hq_line = m.group(1)
        if re.search(r"\bremote\b", hq_line, re.IGNORECASE) and not is_anywhere_remote(hq_line):
            locked.update(_countries_in_span(hq_line))
    for m in RESIDENCY_LOCK_RE.finditer(head):
        locked.update(_countries_in_span(m.group(1)))
    return locked


def without_countries(place, countries):
    for country in countries:
        place = re.sub(rf"\b{re.escape(country)}\b", " ", place)
    return " ".join(part for part in place.split() if part not in {"and", "or", "only"})


def compare_location(offered, desired, workplace):
    if EXCLUSIONS.search(offered):
        return None
    if offered == "worldwide":
        return True if workplace == "remote" else None
    if offered in AMBIGUOUS or desired in AMBIGUOUS:
        return None
    offered_countries = countries_of(offered)
    desired_countries = countries_of(desired)
    if offered_countries and desired_countries and offered_countries.isdisjoint(desired_countries):
        return False
    if offered == desired or includes(offered, desired):
        return True
    if offered_countries & desired_countries:
        offered_locality = without_countries(offered, offered_countries)
        desired_locality = without_countries(desired, desired_countries)
        if desired in COUNTRIES or includes(offered_locality, desired_locality):
            return True
        if not offered_locality:
            return True if workplace == "remote" else None
        return False
    if desired in COUNTRIES or offered_countries and not without_countries(offered, offered_countries):
        return None
    return False


def geography_match(offered, requested, workplace, *, allowed_countries=None, title="", description=""):
    choices = []
    preferred_countries = set(allowed_countries or ())
    if not preferred_countries:
        for raw_choice in requested:
            if not is_anywhere_remote(raw_choice):
                preferred_countries.update(countries_of(location_key(raw_choice)))

    offered_pairs = [(val, location_key(val)) for val in offered]
    explicit_offered_countries = {c for val, place in offered_pairs for c in regional_countries_of(val, place)}
    if not explicit_offered_countries and preferred_countries and (title or description):
        inferred_locked = title_or_desc_restricted_countries(title, description)
        if inferred_locked and inferred_locked.isdisjoint(preferred_countries):
            return False

    for raw_choice in requested:
        if is_anywhere_remote(raw_choice) and workplace == "remote":
            if explicit_offered_countries and preferred_countries and explicit_offered_countries.isdisjoint(preferred_countries):
                choices.append(False)
                continue
            for value, place in offered_pairs:
                if EXCLUSIONS.search(place):
                    choices.append(None)
                    continue
                offered_countries = regional_countries_of(value, place)
                # Country- or region-locked remote postings (e.g. "Germany (Remote)", "Europe Only")
                # only match generic "Remote" if the region overlaps preferred/authorized countries.
                if offered_countries and preferred_countries and offered_countries.isdisjoint(preferred_countries):
                    choices.append(False)
                else:
                    choices.append(True)
            continue
        wanted = location_key(raw_choice)
        if not wanted:
            continue
        for value in offered:
            if not (place := location_key(value)):
                continue
            choices.append(compare_location(place, wanted, workplace))
    return True if True in choices else None if not choices or None in choices else False
