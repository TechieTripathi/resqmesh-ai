"""Communication Agent: bilingual (English + Hindi) situation reports from the current incident board."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from .. import gemini_client as gem
from ..schemas import GeminiSitrep
from .base import AgentTrace, run_with_fallback

SITREP_PROMPT = """You are the Communication Agent of RESQMESH AI. Write a concise situation report (SITREP) for a
district emergency operations centre, in English AND in Hindi (Devanagari), from the JSON board below.

Structure (markdown, short bullets):
1. Current situation (counts by severity, reports received, duplicates merged)
2. Most critical incidents (id, place, what is happening, people/vulnerable if known)
3. Areas requiring assistance (localities ranked)
4. Estimated resource requirements vs available
5. Recommended response actions

Rules:
- Use ONLY facts in the JSON. Never add places, numbers or casualties that are not there.
- Say "unverified location" / "count not stated" where the JSON says so.
- State clearly that the data is {data_label} and that these are AI recommendations awaiting operator verification.
- Keep each language version under 350 words."""

SEV_HI = {"critical": "अति गंभीर", "high": "गंभीर", "medium": "मध्यम", "low": "निम्न"}


def _template(board: dict[str, Any]) -> GeminiSitrep:
    s = board["stats"]
    sev = s["by_severity"]
    label_en = board["data_label"]
    label_hi = "सिम्युलेटेड (अभ्यास) डेटा" if "SIMULATED" in label_en.upper() else "वास्तविक रिपोर्ट"
    crit = board["top_incidents"]

    en = [f"## RESQMESH SITREP - {board['generated_at_ist']}",
          f"_Data: {label_en}. AI-generated recommendations; requires operator verification._", "",
          "### 1. Current situation",
          f"- {s['reports']} reports received → {s['unique_incidents']} unique incidents after {s['duplicates_merged']} duplicates grouped.",
          f"- Critical: {sev.get('critical', 0)} | High: {sev.get('high', 0)} | Medium: {sev.get('medium', 0)} | Low: {sev.get('low', 0)}",
          f"- Awaiting operator verification: {s['awaiting_review']}", "",
          "### 2. Most critical incidents"]
    hi = [f"## रेस्क्यूमेश स्थिति रिपोर्ट - {board['generated_at_ist']}",
          f"_डेटा: {label_hi}। ये AI सुझाव हैं; ऑपरेटर द्वारा सत्यापन आवश्यक है।_", "",
          "### 1. वर्तमान स्थिति",
          f"- कुल {s['reports']} रिपोर्ट प्राप्त → {s['duplicates_merged']} दोहराव समूहित करने के बाद {s['unique_incidents']} अलग घटनाएँ।",
          f"- अति गंभीर: {sev.get('critical', 0)} | गंभीर: {sev.get('high', 0)} | मध्यम: {sev.get('medium', 0)} | निम्न: {sev.get('low', 0)}",
          f"- ऑपरेटर सत्यापन लंबित: {s['awaiting_review']}", "",
          "### 2. सबसे गंभीर घटनाएँ"]
    for inc in crit[:5]:
        place = inc["place"] or "unverified location"
        place_hi = inc["place"] or "स्थान असत्यापित"
        ppl = f"{inc['people']} people" if inc["people"] is not None else "count not stated"
        ppl_hi = f"{inc['people']} लोग" if inc["people"] is not None else "संख्या अज्ञात"
        en.append(f"- **{inc['id']}** ({inc['severity'].upper()}, {place}): {inc['summary']} - {ppl}.")
        hi.append(f"- **{inc['id']}** ({SEV_HI[inc['severity']]}, {place_hi}): {inc.get('summary_hi') or inc['summary']} - {ppl_hi}।")

    en += ["", "### 3. Areas requiring assistance"]
    hi += ["", "### 3. सहायता की आवश्यकता वाले क्षेत्र"]
    for area in board["areas"][:6]:
        en.append(f"- {area['area']}: {area['incidents']} incidents (critical {area['critical']}, high {area['high']})")
        hi.append(f"- {area['area']}: {area['incidents']} घटनाएँ (अति गंभीर {area['critical']}, गंभीर {area['high']})")

    en += ["", "### 4. Estimated resource requirements"]
    hi += ["", "### 4. अनुमानित संसाधन आवश्यकता"]
    for r in board["resources"]:
        if r["recommended"]:
            gap = " ⚠ shortfall" if r["recommended"] > r["available"] else ""
            gap_hi = " ⚠ कमी" if r["recommended"] > r["available"] else ""
            en.append(f"- {r['label']}: need {r['recommended']} {r['unit']}, available {r['available']}{gap}")
            hi.append(f"- {r['label_hi']}: आवश्यकता {r['recommended']}, उपलब्ध {r['available']}{gap_hi}")

    en += ["", "### 5. Recommended actions",
           "- Verify and approve rescue for all CRITICAL incidents first (trapped / roof-level water / medical).",
           "- Call back reporters with unverified locations or unknown head-counts.",
           "- Pre-position boats and medical teams in the areas listed above.",
           "- Re-issue this report after the next operator review cycle."]
    hi += ["", "### 5. अनुशंसित कार्रवाई",
           "- सबसे पहले सभी अति गंभीर घटनाओं (फंसे लोग / छत तक पानी / चिकित्सा) का सत्यापन कर बचाव स्वीकृत करें।",
           "- असत्यापित स्थान या अज्ञात संख्या वाली रिपोर्टों पर कॉल-बैक करें।",
           "- ऊपर दिए क्षेत्रों में नावें और चिकित्सा दल पहले से तैनात करें।",
           "- अगले ऑपरेटर समीक्षा चक्र के बाद यह रिपोर्ट फिर जारी करें।"]
    return GeminiSitrep(english="\n".join(en), hindi="\n".join(hi))


class CommunicationAgent:
    name = "Communication Agent"

    def run(self, board: dict[str, Any], trace: AgentTrace, use_ai: bool = True) -> tuple[GeminiSitrep, str]:
        def gemini():
            prompt = SITREP_PROMPT.format(data_label=board["data_label"])
            payload = json.dumps(board, ensure_ascii=False, default=str)
            return gem.generate_json([f"BOARD JSON:\n{payload}"], GeminiSitrep, prompt, temperature=0.3)

        return run_with_fallback(self.name, trace, gemini, lambda: _template(board), use_ai,
                                 summarize=lambda r: {"english_chars": len(r.english), "hindi_chars": len(r.hindi)})


def ist_now() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).strftime("%d %b %Y, %H:%M IST")


communication_agent = CommunicationAgent()
