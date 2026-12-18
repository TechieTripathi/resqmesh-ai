"""Location resolution without fabrication.

Coordinates come from exactly two places:
  1. GPS sent by the reporter's device                    -> location_source = "gps"
  2. A fixed gazetteer of known localities (approximate)   -> location_source = "gazetteer"
Otherwise the incident is "unverified" and is NOT pinned on the map.
The LLM is never asked for coordinates.

The gazetteer below covers the demo area (Patna, Bihar). Coordinates are approximate
locality centroids for a simulated scenario; replace with an authoritative
district gazetteer for real deployments.
"""
from __future__ import annotations

import math
import re
import unicodedata
from typing import Optional

GAZETTEER: list[dict] = [
    {"name": "Kankarbagh", "lat": 25.5940, "lng": 85.1580, "aliases": ["kankarbagh", "kankar bagh", "kankadbagh", "कंकड़बाग", "कंकरबाग"]},
    {"name": "Rajendra Nagar", "lat": 25.6040, "lng": 85.1610, "aliases": ["rajendra nagar", "rajendranagar", "राजेंद्र नगर", "राजेन्द्र नगर"]},
    {"name": "Patliputra Colony", "lat": 25.6230, "lng": 85.1060, "aliases": ["patliputra colony", "patliputra", "पाटलिपुत्र कॉलोनी", "पाटलिपुत्र"]},
    {"name": "Danapur", "lat": 25.6320, "lng": 85.0470, "aliases": ["danapur", "दानापुर"]},
    {"name": "Digha", "lat": 25.6450, "lng": 85.0890, "aliases": ["digha", "दीघा", "digha ghat", "दीघा घाट"]},
    {"name": "Boring Road", "lat": 25.6130, "lng": 85.1190, "aliases": ["boring road", "बोरिंग रोड"]},
    {"name": "Gardanibagh", "lat": 25.5930, "lng": 85.1210, "aliases": ["gardanibagh", "gardani bagh", "गर्दनीबाग"]},
    {"name": "Phulwari Sharif", "lat": 25.5770, "lng": 85.0790, "aliases": ["phulwari sharif", "phulwari", "फुलवारी शरीफ", "फुलवारी"]},
    {"name": "Mithapur", "lat": 25.5960, "lng": 85.1420, "aliases": ["mithapur", "मीठापुर"]},
    {"name": "Kurji", "lat": 25.6380, "lng": 85.0990, "aliases": ["kurji", "कुर्जी"]},
    {"name": "Patna City", "lat": 25.5960, "lng": 85.2190, "aliases": ["patna city", "patna sahib", "पटना सिटी", "पटना साहिब"]},
    {"name": "Bahadurpur", "lat": 25.6050, "lng": 85.1800, "aliases": ["bahadurpur", "बहादुरपुर"]},
    {"name": "Gandhi Maidan", "lat": 25.6190, "lng": 85.1440, "aliases": ["gandhi maidan", "गांधी मैदान", "गाँधी मैदान"]},
    {"name": "Saidpur", "lat": 25.6100, "lng": 85.1660, "aliases": ["saidpur", "सैदपुर"]},
    {"name": "Anisabad", "lat": 25.5870, "lng": 85.1090, "aliases": ["anisabad", "अनीसाबाद"]},
    {"name": "Ashok Rajpath", "lat": 25.6200, "lng": 85.1650, "aliases": ["ashok rajpath", "अशोक राजपथ"]},
]

DEMO_CENTER = {"lat": 25.6050, "lng": 85.1300, "zoom": 12, "label": "Patna, Bihar (simulated scenario)"}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFC", s or "").lower()
    s = re.sub(r"[^\w\s\u0900-\u097F]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


# Longest aliases first so "patna city" beats "patna".
_ALIAS_INDEX: list[tuple[str, dict]] = sorted(
    ((_norm(a), loc) for loc in GAZETTEER for a in loc["aliases"]), key=lambda x: -len(x[0])
)


def match_locality(*texts: Optional[str]) -> Optional[dict]:
    """Return the first gazetteer locality mentioned in any of the texts."""
    for text in texts:
        if not text:
            continue
        t = f" {_norm(text)} "
        for alias, loc in _ALIAS_INDEX:
            if f" {alias} " in t or (not alias.isascii() and alias in t):
                return loc
    return None


def resolve(
    location_text: Optional[str],
    raw_text: Optional[str],
    reporter_lat: Optional[float],
    reporter_lng: Optional[float],
    location_hint: Optional[str] = None,
) -> dict:
    loc = match_locality(location_text, location_hint, raw_text)
    if reporter_lat is not None and reporter_lng is not None:
        return {
            "lat": reporter_lat,
            "lng": reporter_lng,
            "location_source": "gps",
            "location_match": loc["name"] if loc else None,
        }
    if loc:
        return {"lat": loc["lat"], "lng": loc["lng"], "location_source": "gazetteer", "location_match": loc["name"]}
    return {"lat": None, "lng": None, "location_source": "unverified", "location_match": None}


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
