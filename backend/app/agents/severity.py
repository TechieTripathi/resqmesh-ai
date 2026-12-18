"""Severity Assessment Agent.

Design choice: the LLM extracts facts, a transparent rule scores them. Every point is listed as a
factor so an operator can see exactly why an incident is Critical, and override it.
"""
from __future__ import annotations

from typing import Any

from .base import AgentTrace, run_with_fallback

HAZARD_POINTS = {
    "trapped": (22, "People trapped"),
    "drowning_risk": (22, "Drowning risk / swept away"),
    "missing_person": (18, "Missing person"),
    "structural_collapse": (18, "Structural collapse"),
    "medical_emergency": (18, "Medical emergency"),
    "electrocution": (16, "Electrocution risk (live wire / current in water)"),
    "fire": (15, "Fire"),
    "snake_bite": (14, "Snake bite"),
    "rising_water": (8, "Water rising"),
    "no_food_water": (7, "No food or drinking water"),
    "contaminated_water": (5, "Contaminated water / disease risk"),
    "road_blocked": (2, "Road blocked"),
    "livestock_loss": (2, "Livestock at risk"),
}
WATER_POINTS = {"roof": (20, "Water at roof / upper-floor level"), "chest": (16, "Water chest-deep"),
                "waist": (9, "Water waist-deep"), "knee": (3, "Water knee-deep")}
VULN_POINTS = {"infants": 9, "pregnant": 9, "disabled": 7, "elderly": 7, "injured": 7, "sick": 6, "children": 6}

LEVELS = [(60, "critical"), (40, "high"), (20, "medium"), (0, "low")]


def level_for(score: float) -> str:
    return next(lvl for cut, lvl in LEVELS if score >= cut)


def assess(ex: dict[str, Any], *, has_media: bool, corroborating_reports: int, location_source: str) -> dict[str, Any]:
    factors: list[dict[str, Any]] = []

    def add(points: float, label: str, detail: str = "") -> None:
        factors.append({"factor": label, "points": round(points, 1), "detail": detail})

    if not ex.get("is_disaster_related", True):
        add(0, "Not disaster-related", "Agent judged the report unrelated to the flood; capped at Low.")
        return _finish(factors, ex, has_media, location_source, cap="low")

    if ex.get("is_life_threatening"):
        add(25, "Life-threatening situation", ex.get("risk_note") or "")
    for h in ex.get("hazards") or []:
        if h in HAZARD_POINTS:
            pts, label = HAZARD_POINTS[h]
            add(pts, label)
    wl = ex.get("water_level")
    if wl in WATER_POINTS:
        pts, label = WATER_POINTS[wl]
        add(pts, label)

    vuln = ex.get("vulnerable_groups") or []
    if vuln:
        pts = min(20, sum(VULN_POINTS.get(v, 4) for v in vuln))
        add(pts, "Vulnerable people", ", ".join(vuln))

    n = ex.get("people_affected")
    if n is not None:
        pts = 15 if n >= 20 else 11 if n >= 10 else 7 if n >= 5 else 3 if n >= 1 else 0
        if pts:
            add(pts, "People affected", f"{n} ({ex.get('people_count_basis', 'stated')})")

    needs = set(ex.get("needs") or [])
    if needs & {"medical", "ambulance"} and not set(ex.get("hazards") or []) & {"medical_emergency"}:
        add(8, "Medical help requested")
    if needs & {"food", "drinking_water"}:
        add(6, "Food / drinking water needed")
    if needs & {"shelter", "evacuation"}:
        add(4, "Shelter / evacuation requested")

    ts = ex.get("time_sensitivity")
    if ts == "immediate":
        add(8, "Needs immediate response")
    elif ts == "hours":
        add(3, "Needs response within hours")

    if has_media:
        add(3, "Photo/video/audio evidence attached")
    if corroborating_reports > 0:
        add(min(9, 3 * corroborating_reports), "Corroborated by other reports", f"{corroborating_reports} similar report(s)")

    return _finish(factors, ex, has_media, location_source)


def _finish(factors, ex, has_media, location_source, cap: str | None = None) -> dict[str, Any]:
    score = min(100.0, sum(f["points"] for f in factors))
    level = cap or level_for(score)

    conf = float(ex.get("confidence") or 0.4)
    conf_notes = []
    if location_source == "unverified":
        conf -= 0.1
        conf_notes.append("location unverified")
    if ex.get("people_affected") is None:
        conf -= 0.05
        conf_notes.append("people count unknown")
    if has_media and "gemini" in " ".join(ex.get("source_agents", [])).lower():
        conf += 0.05
    conf = round(max(0.05, min(0.99, conf)), 2)

    top = sorted([f for f in factors if f["points"] > 0], key=lambda f: -f["points"])[:3]
    why = "; ".join(f["factor"] + (f" ({f['detail']})" if f["detail"] and len(f["detail"]) < 60 else "") for f in top)
    reasoning = f"Rated {level.upper()} (score {score:.0f}/100)" + (f" because: {why}." if why else ".")
    if ex.get("risk_note"):
        reasoning += f" Agent note: {ex['risk_note']}"
    if conf_notes:
        reasoning += f" Confidence reduced: {', '.join(conf_notes)}."
    reasoning += " AI recommendation - requires operator verification."
    return {"severity": level, "score": round(score, 1), "factors": factors, "confidence": conf, "reasoning": reasoning}


class SeverityAgent:
    name = "Severity Assessment Agent"

    def run(self, ex: dict, *, has_media: bool, corroborating_reports: int, location_source: str, trace: AgentTrace) -> dict:
        result, _ = run_with_fallback(
            self.name, trace, None,
            lambda: assess(ex, has_media=has_media, corroborating_reports=corroborating_reports, location_source=location_source),
            summarize=lambda r: {"severity": r["severity"], "score": r["score"], "confidence": r["confidence"]},
        )
        return result


severity_agent = SeverityAgent()
