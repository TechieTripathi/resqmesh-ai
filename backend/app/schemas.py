"""Pydantic models: Gemini response schemas (no defaults: Gemini rejects them) and API payloads."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

Hazard = Literal[
    "rising_water", "trapped", "structural_collapse", "electrocution", "drowning_risk",
    "medical_emergency", "missing_person", "fire", "snake_bite", "contaminated_water",
    "no_food_water", "road_blocked", "livestock_loss",
]
Vulnerable = Literal["elderly", "children", "infants", "pregnant", "disabled", "sick", "injured"]
Need = Literal[
    "rescue_boat", "evacuation", "medical", "ambulance", "food", "drinking_water", "shelter",
    "search", "power_cut", "information",
]
WaterLevel = Literal["none", "ankle", "knee", "waist", "chest", "roof", "unknown"]

HAZARDS: tuple[str, ...] = Hazard.__args__  # type: ignore[attr-defined]
VULNERABLE: tuple[str, ...] = Vulnerable.__args__  # type: ignore[attr-defined]
NEEDS: tuple[str, ...] = Need.__args__  # type: ignore[attr-defined]


class GeminiExtraction(BaseModel):
    """What a perception agent (text / vision / audio) must return. Unknown => null / empty."""

    summary: str = Field(description="1-2 sentence factual English summary of the emergency. No speculation.")
    summary_hi: str = Field(description="The same summary in Hindi (Devanagari).")
    language: Literal["en", "hi", "hinglish", "other", "none"] = Field(
        description="Language of the reporter's words. 'none' if there are no words (e.g. a photo only)."
    )
    transcript: Optional[str] = Field(description="Verbatim speech transcript in the original language, if audio/video speech exists; else null.")
    translation_en: Optional[str] = Field(description="English translation of the reporter's words if they were not English; else null.")
    location_text: Optional[str] = Field(
        description="Place exactly as the reporter named it (locality, landmark, village). null if no place is named. NEVER guess a place from visuals."
    )
    landmarks: list[str] = Field(description="Landmarks named by the reporter or clearly readable in the media (signboards). Empty if none.")
    people_affected: Optional[int] = Field(
        description="Number of people needing help ONLY if stated or clearly countable in the media. null if unknown. Never estimate a crowd."
    )
    people_count_basis: Literal["stated", "counted_in_media", "unknown"]
    vulnerable_groups: list[Vulnerable]
    hazards: list[Hazard]
    needs: list[Need]
    water_level: WaterLevel = Field(description="Water depth relative to people/buildings, only if stated or visible.")
    is_life_threatening: bool = Field(description="True only if there is a stated or visible immediate risk to life.")
    time_sensitivity: Literal["immediate", "hours", "day", "unknown"]
    is_disaster_related: bool = Field(description="False for spam, jokes or unrelated messages.")
    evidence: list[str] = Field(description="Short quotes from the report or concrete visual/audio observations supporting the facts above.")
    uncertainties: list[str] = Field(description="What is unclear or unverifiable (e.g. 'location not stated', 'count not visible').")
    risk_note: str = Field(description="One sentence on why this may or may not be urgent, citing the evidence.")
    confidence: float = Field(description="0.0-1.0 confidence that the extracted facts are correct.")


class GeminiSitrep(BaseModel):
    english: str = Field(description="Situation report in English, markdown, <= 350 words.")
    hindi: str = Field(description="The same situation report in Hindi (Devanagari), markdown.")


class OverrideRequest(BaseModel):
    severity: Optional[Literal["critical", "high", "medium", "low"]] = None
    status: Optional[Literal["new", "verified", "resources_approved", "in_progress", "resolved", "false_report"]] = None
    duplicate_group: Optional[str] = None  # "" to detach from a group
    approve_resources: Optional[bool] = None
    reason: str = Field(min_length=3, max_length=500)
    operator: str = Field(default="operator", max_length=80)


class SitrepRequest(BaseModel):
    use_ai: bool = True
