"""Shared extraction logic for the perception agents (Text, Vision, Audio).

* `SYSTEM_PROMPT` - the anti-fabrication contract every perception agent runs under.
* `normalize()`    - clamps / de-duplicates Gemini output.
* `keyword_extract()` - rule-based Hindi/English/Hinglish fallback used when Gemini is unavailable.
* `merge()`        - combines outputs when one report carries several modalities.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Optional

from ..geo import match_locality
from ..schemas import HAZARDS, NEEDS, VULNERABLE, GeminiExtraction

SYSTEM_PROMPT = """You are the {agent} inside RESQMESH AI, a flood-response triage system used by Indian
district emergency operators. A citizen has submitted an emergency report. Extract structured facts.

Hard rules:
- Only state what the report says or what is clearly visible/audible in the media.
- NEVER invent or infer place names, coordinates, people's names, or casualty/people counts.
  If a value is not given, use null, an empty list, or "unknown".
- Do not identify any person from their face or voice.
- Reports may be in Hindi (Devanagari), English or Hinglish (Hindi in Latin script). Summaries in English and Hindi.
- `evidence` items are short literal quotes or concrete observations ("water at window level", "child on roof").
- Put anything unclear in `uncertainties`. Lower `confidence` when evidence is thin, blurry or ambiguous.
- Your output is a recommendation for a human operator, not a decision.
{extra}"""

WATER_ORDER = ["unknown", "none", "ankle", "knee", "waist", "chest", "roof"]

# --------------------------------------------------------------------------- lexicon (fallback)
LEX: dict[str, dict[str, list[str]]] = {
    "hazards": {
        "trapped": ["trapped", "stuck", "stranded", "cannot get out", "can't get out", "फंसे", "फँसे", "फंसा", "फँसा", "फंसी",
                    "fanse", "phanse", "phase hue", "fase", "fasa", "funse", "nikal nahi"],
        "rising_water": ["water rising", "water level rising", "water is rising", "water entering", "पानी बढ़", "पानी घुस",
                         "paani badh", "pani badh", "paani ghus", "pani ghus", "rising fast", "बढ़ रहा"],
        "structural_collapse": ["collapse", "collapsed", "wall fell", "roof fell", "cracks", "गिर गई", "गिर गया", "ढह",
                                "gir gayi", "gir gaya", "dhah", "deewar gir", "दीवार गिर"],
        "electrocution": ["electric wire", "electric pole", "power line", "electric shock", "electrocut", "live wire", "current lag", "current aa", "current in the water", "करंट", "बिजली का तार", "bijli ka taar", "karant", "transformer"],
        "drowning_risk": ["drowning", "drown", "swept away", "डूब", "बह गया", "बह गई", "doob", "dub rahe", "beh gaya", "bah gaya"],
        "medical_emergency": ["unconscious", "not breathing", "heart attack", "bleeding", "labour pain", "labor pain",
                              "बेहोश", "प्रसव", "behosh", "seizure", "critical condition", "oxygen", "dialysis"],
        "missing_person": ["missing", "लापता", "गायब", "lapata", "gayab", "not found", "kho gaya", "खो गया"],
        "snake_bite": ["snake", "सांप", "साँप", "saanp", "sanp"],
        "fire": ["fire", "आग", " aag "],
        "contaminated_water": ["dirty water", "contaminated", "diarrhea", "diarrhoea", "दस्त", "गंदा पानी", "ganda paani", "vomiting"],
        "no_food_water": ["no food", "nothing to eat", "no drinking water", "भूखे", "खाना नहीं", "khana nahi", "khaana nahi",
                          "पीने का पानी नहीं", "peene ka paani nahi", "without food"],
        "road_blocked": ["road blocked", "road cut", "road washed", "सड़क बंद", "rasta band", "सड़क बह"],
        "livestock_loss": ["cattle", "cows", "buffalo", "मवेशी", "भैंस", "bhains", "goats"],
    },
    "vulnerable": {
        "elderly": ["elderly", "old man", "old woman", "old lady", "बुजुर्ग", "बूढ़", "buzurg", "bujurg", "grandmother",
                    "grandfather", "दादी", "दादा", "nani", "dadi", "year old mother", "senior citizen"],
        "children": ["child", "children", "kids", " boy ", " girl ", "बच्च", "बालक", "बालिका", "bachche", "bacche", "bachcha", "school students"],
        "infants": ["infant", "baby", "newborn", "नवजात", "शिशु", "month old", "months old", "महीने का"],
        "pregnant": ["pregnant", "गर्भवती", "garbhvati", "pregnancy", "प्रसव", "labour pain", "labor pain", "delivery"],
        "disabled": ["disabled", "wheelchair", "विकलांग", "दिव्यांग", "divyang", "paralysed", "paralyzed", "bedridden", "cannot walk"],
        "sick": ["sick", "बीमार", "bimar", "beemar", "diabetic", "dialysis", "fever", "बुखार", "bukhar", "patient", "asthma"],
        "injured": ["injured", "घायल", "ghayal", "bleeding", "fracture", "hurt"],
    },
    "needs": {
        "rescue_boat": ["boat", "नाव", "naav", " nav ", "rescue", "बचाओ", "bachao", "बचा लो", "bacha lo", "nikalo", "निकालो"],
        "evacuation": ["evacuate", "evacuation", "shift us", "take us out", "निकाल", "nikal", "safe place"],
        "medical": ["doctor", "medicine", "दवा", "दवाइ", "oxygen", "ऑक्सीजन", "dawa", "dawai", "medical", "insulin", "first aid", "डॉक्टर"],
        "ambulance": ["ambulance", "एम्बुलेंस", "एंबुलेंस", "hospital"],
        "food": ["food", "खाना", "भोजन", "khana", "khaana", "ration", "राशन", "भूखे", "bhookhe", "milk", "दूध"],
        "drinking_water": ["drinking water", "पीने का पानी", "peene ka paani", "water bottle", "clean water"],
        "shelter": ["shelter", "camp", "शिविर", "rahat shivir", "relief camp", "no place to stay"],
        "search": ["missing", "search", "लापता", "lapata", "find my", "dhoondh", "ढूंढ"],
        "power_cut": ["cut the power", "electric wire", "live wire", "current lag", "current in the water", "करंट", "switch off power", "bijli kaat", "transformer"],
        "information": ["which road", "is it safe", "information", "जानकारी", "helpline number", "when will", "kab tak",
                        "where is the relief camp", "kaun sa rasta"],
    },
    "water": {
        "roof": ["roof", "rooftop", "terrace", "छत", "chhat", "chat par", "first floor", "पहली मंजिल", "second floor"],
        "chest": ["chest", "neck", "गले तक", "सीने", "chest-deep", "chest deep", "गर्दन"],
        "waist": ["waist", "कमर", "kamar"],
        "knee": ["knee", "घुटने", "ghutne", "ghutno"],
        "ankle": ["ankle", "टखने"],
    },
}

URGENT_WORDS = ["urgent", "urgently", "immediately", "asap", "right now", "jaldi", "जल्दी", "turant", "तुरंत", "please help",
                "help!", "sos", "emergency", "मदद", "madad", "बचाओ", "bachao"]
FLOOD_WORDS = ["flood", "बाढ़", "baadh", "badh", "paani", "pani", "पानी", "water", "waterlog", "jalbhar", "जलभराव", "rain", "बारिश"]

NUM_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "छः": 6, "सात": 7, "आठ": 8, "नौ": 9,
    "दस": 10, "बारह": 12, "पंद्रह": 15, "बीस": 20, "तीस": 30, "चालीस": 40, "पचास": 50,
    "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "saat": 7, "aath": 8, "das": 10, "bees": 20,
}
PEOPLE_WORDS = ["छात्र", "chhatra", "teachers", "families", "family", "लोगों", "व्यक्ति", "people", "persons", "person", "members", "family members", "log", "लोग", "सदस्य", "sadasya", "children",
                "kids", "बच्चे", "bachche", "students", "families", "परिवार", "parivar", "residents", "villagers", "women", "men",
                "elderly", "jan", "जन", "aadmi", "आदमी", "workers", "patients"]
FAMILY_MULTIPLIER_WORDS = ["families", "परिवार", "parivar", "ghar", "घर", "houses"]


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFC", s or "").lower()
    s = s.replace("’", "'")
    return f" {re.sub(r'\s+', ' ', s)} "


NEGATIONS = ("no ", "not ", "nobody ", "no one ", "none ", "never ", "without ")


def _has(text: str, words: list[str]) -> bool:
    """Keyword hit, ignoring simple English negations like 'nobody trapped'."""
    for w in words:
        w = w.lower()
        start = text.find(w)
        while start != -1:
            before = text[max(0, start - 12):start]
            if not any(before.endswith(n) or before.endswith(n + "is ") or before.endswith(n + "are ") for n in NEGATIONS):
                return True
            start = text.find(w, start + 1)
    return False


AGE_RE = re.compile(r"(?:(\d{1,3})\s*[- ]?(?:year|yr|sal|साल|वर्ष)s?[- ]?(?:old|ki|ka|की|का)?|above\s+(\d{2})|over\s+(\d{2}))")


def ages_mentioned(text: str) -> list[int]:
    out = []
    for m in AGE_RE.finditer(text.lower()):
        val = next((g for g in m.groups() if g), None)
        if val and 0 < int(val) < 115:
            out.append(int(val))
    return out


def detect_language(text: str) -> str:
    if not text or not text.strip():
        return "none"
    dev = sum(1 for c in text if "\u0900" <= c <= "\u097F")
    letters = sum(1 for c in text if c.isalpha())
    if letters and dev / letters > 0.3:
        return "hi"
    t = _norm(text)
    hinglish_markers = [" hai ", " hain ", " log ", " paani ", " pani ", " madad ", " bachao ", " ghar ", " mein ", " nahi ",
                        " kripya ", " jaldi ", " bhej", " hum ", " hamare ", " ka ", " ki "]
    if sum(m in t for m in hinglish_markers) >= 2:
        return "hinglish"
    return "en"


def extract_people_count(text: str) -> Optional[int]:
    """Only counts that are explicitly written next to a people word. Never estimates."""
    t = _norm(text)
    tokens = re.findall(r"[\w\u0900-\u097F]+", t)
    best: Optional[int] = None
    for i, tok in enumerate(tokens):
        n: Optional[int] = None
        if tok.isdigit():
            n = int(tok)
        elif tok in NUM_WORDS:
            n = NUM_WORDS[tok]
        if n is None or n <= 0 or n > 5000:
            continue
        prev = " ".join(tokens[max(0, i - 2):i])
        if re.search(r"(family|parivar|परिवार) of$|family of", prev) and not window_is_age(tokens, i):
            best = max(best or 0, n)
            continue
        window = " ".join(tokens[i + 1:i + 4])
        if any(re.search(rf"(^|\s){re.escape(w)}($|\s)", window) for w in PEOPLE_WORDS):
            # "3 families" ≈ unknown individuals: record families only as a lower bound
            best = max(best or 0, n)
    return best


def window_is_age(tokens: list[str], i: int) -> bool:
    return any(t in ("year", "years", "yr", "sal", "साल", "वर्ष") for t in tokens[i + 1:i + 3])


def numbers_mentioned(text: str) -> set[str]:
    """Digits and number words, normalised - used as a cheap cross-language duplicate signal."""
    t = _norm(text).translate(str.maketrans("०१२३४५६७८९", "0123456789"))
    out = set(re.findall(r"\b\d{1,4}\b", t))
    for tok in re.findall(r"[\w\u0900-\u097F]+", t):
        if tok in NUM_WORDS:
            out.add(str(NUM_WORDS[tok]))
    return out


def keyword_extract(text: str, agent_name: str = "Text Agent") -> dict[str, Any]:
    t = _norm(text)
    hazards = [h for h, words in LEX["hazards"].items() if _has(t, words)]
    vulnerable = [v for v, words in LEX["vulnerable"].items() if _has(t, words)]
    needs = [n for n, words in LEX["needs"].items() if _has(t, words)]
    water = "unknown"
    for level in ["roof", "chest", "waist", "knee", "ankle"]:
        if _has(t, LEX["water"][level]):
            water = level
            break
    if "rising_water" in hazards and water == "unknown":
        water = "unknown"
    if "medical_emergency" in hazards and "ambulance" not in needs:
        needs.append("medical")
    if ("trapped" in hazards or water in ("roof", "chest")) and "rescue_boat" not in needs:
        needs.append("rescue_boat")

    for age in ages_mentioned(text):
        if age >= 60 and "elderly" not in vulnerable:
            vulnerable.append("elderly")
        elif age <= 14 and "children" not in vulnerable:
            vulnerable.append("children")
    # animals stuck is not people trapped
    if "livestock_loss" in hazards and "trapped" in hazards and not vulnerable and not _has(t, PEOPLE_WORDS[:12]):
        hazards.remove("trapped")
        if "rescue_boat" in needs and water not in ("roof", "chest"):
            needs.remove("rescue_boat")

    loc = match_locality(text)
    people = extract_people_count(text)
    life = bool(set(hazards) & {"trapped", "drowning_risk", "structural_collapse", "electrocution",
                                "medical_emergency", "missing_person", "fire", "snake_bite"}) or water in ("roof", "chest")
    urgent = _has(t, URGENT_WORDS)
    related = bool(hazards or needs or water != "unknown" or _has(t, FLOOD_WORDS))
    lang = detect_language(text)

    evidence = []
    for kw_group in (LEX["hazards"], LEX["vulnerable"]):
        for words in kw_group.values():
            for w in words:
                if w.lower() in t and len(evidence) < 5:
                    idx = t.find(w.lower())
                    snippet = t[max(0, idx - 30): idx + len(w) + 30].strip()
                    evidence.append(f"…{snippet}…")
                    break
    uncertainties = ["Rule-based keyword extraction (AI offline): verify facts with the reporter."]
    if not loc:
        uncertainties.append("No known locality found in text.")
    if people is None:
        uncertainties.append("Number of people not stated.")

    snippet = re.sub(r"\s+", " ", text.strip())
    snippet = snippet[:220] + ("…" if len(snippet) > 220 else "")
    confidence = 0.45 if lang == "en" else 0.35
    return {
        "summary": snippet,
        "summary_hi": snippet if lang == "hi" else "",
        "language": lang,
        "transcript": None,
        "translation_en": None,
        "location_text": loc["name"] if loc else None,
        "landmarks": [],
        "people_affected": people,
        "people_count_basis": "stated" if people is not None else "unknown",
        "vulnerable_groups": vulnerable,
        "hazards": hazards,
        "needs": needs,
        "water_level": water,
        "is_life_threatening": life,
        "time_sensitivity": "immediate" if (life or urgent) else ("hours" if needs else "unknown"),
        "is_disaster_related": related,
        "evidence": evidence,
        "uncertainties": uncertainties,
        "risk_note": "Keyword rules flagged: " + (", ".join(hazards + vulnerable) or "no specific hazard words") + ".",
        "confidence": confidence,
        "source_agents": [agent_name],
    }


def empty_media_extract(agent_name: str, modality: str, caption: str | None) -> dict[str, Any]:
    """Fallback when media cannot be analysed without AI: preserve the file, rely on any caption."""
    base = keyword_extract(caption or "", agent_name) if caption else keyword_extract("", agent_name)
    base["summary"] = (base["summary"] or f"{modality.capitalize()} report received; content not analysed (AI offline).")
    base["uncertainties"] = [f"{modality.capitalize()} content was NOT analysed (Gemini unavailable). Operator must review the file."] + base["uncertainties"]
    base["confidence"] = 0.2
    return base


def normalize(ex: GeminiExtraction | dict, agent_name: str) -> dict[str, Any]:
    d = ex.model_dump() if isinstance(ex, GeminiExtraction) else dict(ex)
    d["confidence"] = max(0.0, min(1.0, float(d.get("confidence") or 0.0)))
    for key, allowed in (("hazards", HAZARDS), ("vulnerable_groups", VULNERABLE), ("needs", NEEDS)):
        d[key] = list(dict.fromkeys(x for x in (d.get(key) or []) if x in allowed))
    pa = d.get("people_affected")
    if pa is not None and (not isinstance(pa, int) or pa < 0 or pa > 100000):
        d["people_affected"] = None
    if d.get("people_affected") is None:
        d["people_count_basis"] = "unknown"
    if d.get("location_text") in ("", "null", "None", "unknown", "Unknown"):
        d["location_text"] = None
    d["evidence"] = [e for e in (d.get("evidence") or []) if e][:8]
    d["uncertainties"] = [u for u in (d.get("uncertainties") or []) if u][:8]
    d["source_agents"] = [agent_name]
    return d


def merge(parts: list[dict[str, Any]]) -> dict[str, Any]:
    """Combine extractions from several agents for one report (e.g. photo + caption)."""
    if len(parts) == 1:
        return parts[0]
    # Primary = the most confident part (usually the media agent, which also saw the caption).
    primary = max(parts, key=lambda p: p.get("confidence", 0))
    out = dict(primary)

    def union(key: str) -> list:
        return list(dict.fromkeys(x for p in parts for x in (p.get(key) or [])))

    for key in ("hazards", "vulnerable_groups", "needs", "landmarks", "evidence", "uncertainties", "source_agents"):
        out[key] = union(key)
    counts = [p["people_affected"] for p in parts if p.get("people_affected") is not None]
    out["people_affected"] = max(counts) if counts else None
    out["people_count_basis"] = next((p["people_count_basis"] for p in parts
                                      if p.get("people_affected") == out["people_affected"] and out["people_affected"] is not None),
                                     "unknown")
    out["water_level"] = max((p.get("water_level", "unknown") for p in parts), key=lambda w: WATER_ORDER.index(w) if w in WATER_ORDER else 0)
    out["is_life_threatening"] = any(p.get("is_life_threatening") for p in parts)
    out["is_disaster_related"] = any(p.get("is_disaster_related") for p in parts)
    order = ["unknown", "day", "hours", "immediate"]
    out["time_sensitivity"] = max((p.get("time_sensitivity", "unknown") for p in parts), key=lambda x: order.index(x) if x in order else 0)
    out["location_text"] = next((p["location_text"] for p in parts if p.get("location_text")), None)
    out["transcript"] = next((p["transcript"] for p in parts if p.get("transcript")), None)
    out["translation_en"] = next((p["translation_en"] for p in parts if p.get("translation_en")), None)
    out["confidence"] = round(sum(p.get("confidence", 0) for p in parts) / len(parts), 2)
    out["risk_note"] = " ".join(dict.fromkeys(p.get("risk_note", "") for p in parts if p.get("risk_note")))
    return out
