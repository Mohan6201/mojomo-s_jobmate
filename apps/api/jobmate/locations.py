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
    **dict.fromkeys(("new york", "san francisco", "seattle", "austin", "chicago", "boston",
                     "los angeles", "washington dc"), "united states"),
}
COUNTRIES = {"india", "united states", "united kingdom", "canada", "australia", "germany", "singapore",
             "united arab emirates", "ireland", "netherlands", "new zealand"}
MODE = re.compile(r"\b(remote|hybrid|on[- ]?site)\b", re.I)
EXCLUSIONS = re.compile(r"\b(except|excluding|exclude|excluded|not eligible|outside)\b")
AMBIGUOUS = {"apac", "emea", "americas", "asia", "europe", "north america", "flexible",
             "multiple locations", "various locations", "not specified", "unspecified", "only"}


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


def geography_match(offered, requested, workplace):
    choices = [compare_location(place, wanted, workplace)
               for value in offered if (place := location_key(value))
               for choice in requested if (wanted := location_key(choice))]
    return True if True in choices else None if not choices or None in choices else False
