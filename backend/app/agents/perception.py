"""Perception agents: Text Agent, Vision Agent, Audio Agent.

Each one turns raw citizen input into the same structured `extraction` dict, using Gemini
when available and the rule-based fallback otherwise.
"""
from __future__ import annotations

from typing import Any, Optional

from .. import gemini_client as gem
from ..schemas import GeminiExtraction
from .base import AgentTrace, run_with_fallback
from .extraction import SYSTEM_PROMPT, empty_media_extract, keyword_extract, normalize


def _summ(ex: dict[str, Any]) -> dict[str, Any]:
    return {
        "summary": ex.get("summary"),
        "location_text": ex.get("location_text"),
        "people_affected": ex.get("people_affected"),
        "hazards": ex.get("hazards"),
        "confidence": ex.get("confidence"),
    }


# --------------------------------------------------------------------------- Text Agent
class TextAgent:
    name = "Text Agent"
    extra = (
        "You are reading a written report (SMS, social post, helpline note, or a caption). "
        "Hinglish words: 'paani'=water, 'chhat'=roof, 'bachao'=save us, 'fanse'=trapped, 'buzurg'=elderly, 'naav'=boat."
    )

    def run(self, text: str, trace: AgentTrace, use_ai: bool = True) -> tuple[dict, str]:
        def gemini():
            prompt = f"Citizen report (verbatim, between markers):\n<<<\n{text}\n>>>"
            ex = gem.generate_json([prompt], GeminiExtraction, SYSTEM_PROMPT.format(agent=self.name, extra=self.extra))
            return normalize(ex, self.name)

        return run_with_fallback(self.name, trace, gemini, lambda: keyword_extract(text, self.name), use_ai, _summ)


# --------------------------------------------------------------------------- Vision Agent
class VisionAgent:
    name = "Vision Agent"
    extra = (
        "You are looking at a photo or short video sent from a flood zone. Describe only what is visible: water depth "
        "relative to people/doors/vehicles, people on roofs, children/elderly visible, damaged structures, live wires, "
        "boats. Count people only if clearly countable. Read signboards for landmarks but do NOT guess the city or "
        "locality from scenery. If the media does not look like a disaster scene, set is_disaster_related=false. "
        "For video, also transcribe any speech."
    )

    def run(self, data: bytes, mime: str, caption: Optional[str], trace: AgentTrace, use_ai: bool = True) -> tuple[dict, str]:
        modality = "video" if mime.startswith("video/") else "image"

        def gemini():
            parts: list[Any] = [gem.media_part(data, mime)]
            parts.append(
                f"Reporter's caption (may be empty, may be Hindi):\n<<<\n{caption or ''}\n>>>\n"
                f"Analyse the {modality} together with the caption."
            )
            ex = gem.generate_json(parts, GeminiExtraction, SYSTEM_PROMPT.format(agent=self.name, extra=self.extra))
            return normalize(ex, self.name)

        return run_with_fallback(
            self.name, trace, gemini, lambda: empty_media_extract(self.name, modality, caption), use_ai, _summ
        )


# --------------------------------------------------------------------------- Audio Agent
class AudioAgent:
    name = "Audio Agent"
    extra = (
        "You are listening to a voice message. First transcribe it verbatim in the original language (transcript), "
        "then translate to English (translation_en) if it is not English. Note background sounds only if relevant "
        "(rushing water, screaming) and mark them as audio observations in evidence."
    )

    def run(self, data: bytes | None, mime: str | None, transcript: Optional[str], trace: AgentTrace,
            use_ai: bool = True) -> tuple[dict, str]:
        """`data` is the audio file. `transcript` is used when only a transcript exists (simulated voice notes)."""

        def gemini():
            if data:
                parts: list[Any] = [gem.media_part(data, mime or "audio/mpeg"),
                                    f"Optional note from the operator who received the call:\n<<<\n{transcript or ''}\n>>>"]
            else:
                parts = [f"Transcript of a voice message (verbatim):\n<<<\n{transcript}\n>>>"]
            ex = gem.generate_json(parts, GeminiExtraction, SYSTEM_PROMPT.format(agent=self.name, extra=self.extra))
            out = normalize(ex, self.name)
            if not data and transcript and not out.get("transcript"):
                out["transcript"] = transcript
            return out

        def fallback():
            if transcript:
                ex = keyword_extract(transcript, self.name)
                ex["transcript"] = transcript
                if data:
                    ex["uncertainties"].insert(0, "Audio file not transcribed (AI offline); used the attached note only.")
                return ex
            return empty_media_extract(self.name, "audio", None)

        return run_with_fallback(self.name, trace, gemini, fallback, use_ai, _summ)


text_agent = TextAgent()
vision_agent = VisionAgent()
audio_agent = AudioAgent()
