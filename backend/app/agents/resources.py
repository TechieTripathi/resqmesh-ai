"""Resource Allocation Agent.

Maps extracted needs and hazards to rescue resources and checks them against inventory.
Output is ALWAYS a recommendation (status "recommended"); nothing is dispatched automatically.
"""
from __future__ import annotations

import math
from typing import Any

from .base import AgentTrace, run_with_fallback

# Simulated district inventory for the demo (type, label, Hindi label, unit, total)
DEFAULT_INVENTORY = [
    ("rescue_team", "NDRF/SDRF rescue team", "एनडीआरएफ/एसडीआरएफ बचाव दल", "teams", 8),
    ("boat", "Motor rescue boat", "मोटर बचाव नाव", "boats", 14),
    ("search_team", "Search & dive team", "खोज एवं गोताखोर दल", "teams", 3),
    ("ambulance", "Ambulance", "एम्बुलेंस", "vehicles", 10),
    ("medical_team", "Mobile medical team", "चलित चिकित्सा दल", "teams", 6),
    ("medical_kit", "First-aid / medical kit", "प्राथमिक चिकित्सा किट", "kits", 120),
    ("food_packet", "Dry ration / food packet", "सूखा राशन पैकेट", "packets", 2000),
    ("water_litres", "Drinking water", "पीने का पानी", "litres", 6000),
    ("shelter_place", "Relief camp place", "राहत शिविर स्थान", "places", 800),
    ("power_crew", "Electricity board crew", "बिजली विभाग दल", "crews", 4),
]


def recommend(ex: dict[str, Any], severity: str, location_source: str, confidence: float) -> dict[str, Any]:
    hazards = set(ex.get("hazards") or [])
    needs = set(ex.get("needs") or [])
    vuln = set(ex.get("vulnerable_groups") or [])
    wl = ex.get("water_level")
    n = ex.get("people_affected")
    n_known = n is not None
    people = n if n_known else 1
    items: list[dict[str, Any]] = []
    actions: list[str] = []

    def add(rtype: str, qty: int, reason: str) -> None:
        for it in items:
            if it["type"] == rtype:
                it["quantity"] = max(it["quantity"], qty)
                if reason not in it["reason"]:
                    it["reason"] += f"; {reason}"
                return
        items.append({"type": rtype, "quantity": max(1, int(qty)), "reason": reason})

    if not ex.get("is_disaster_related", True):
        actions.append("Verify with reporter before any response - report may be unrelated.")
        return {"items": [], "actions": actions, "status": "recommended", "quantity_basis": "n/a"}

    rescue = bool(hazards & {"trapped", "drowning_risk"}) or wl in ("roof", "chest") or needs & {"rescue_boat", "evacuation"}
    if rescue:
        add("boat", math.ceil(people / 8), "Water rescue / evacuation" + ("" if n_known else " (count unknown: minimum 1)"))
        add("rescue_team", 1 if people <= 20 else 2, "Trained crew for water rescue")
    if hazards & {"structural_collapse"}:
        add("rescue_team", 1, "Collapse search and extraction")
        add("ambulance", 1, "Possible injuries from collapse")
    if hazards & {"missing_person"} or "search" in needs or "drowning_risk" in hazards:
        add("search_team", 1, "Search for missing / swept-away person")
    medical = hazards & {"medical_emergency", "snake_bite"} or vuln & {"injured", "pregnant", "sick"} or needs & {"medical", "ambulance"}
    if medical:
        add("ambulance", 1, "Patient transfer" + (" (boat-ambulance if road flooded)" if rescue else ""))
        add("medical_kit", max(1, math.ceil(people / 10)), "On-site first aid")
        if severity in ("critical", "high") or vuln & {"pregnant", "infants"}:
            add("medical_team", 1, "Paramedic support for vulnerable patient")
    if "electrocution" in hazards or "power_cut" in needs:
        add("power_crew", 1, "Isolate power supply in the area")
        actions.append("Ask electricity board to isolate supply before rescuers enter the water.")
    if "food" in needs or "no_food_water" in hazards:
        add("food_packet", people * 3, f"3 packets per person for 1 day{'' if n_known else ' (count unknown)'}")
    if "drinking_water" in needs or "no_food_water" in hazards or "contaminated_water" in hazards:
        add("water_litres", people * 5, "5 L per person per day")
    if "shelter" in needs or "evacuation" in needs:
        add("shelter_place", people, "Relief camp places for evacuees")

    if location_source == "unverified":
        actions.insert(0, "Call back the reporter to confirm exact location before deploying.")
    if confidence < 0.5:
        actions.append("Low AI confidence: verify facts by phone callback or field check.")
    if not n_known:
        actions.append("Number of people not stated: confirm head-count with reporter.")
    if "information" in needs and not items:
        actions.append("Reply with helpline / relief-camp information (no field resource needed).")
    actions.append("AI recommendation only - dispatch requires operator approval.")
    return {"items": items, "actions": actions, "status": "recommended",
            "quantity_basis": "stated head-count" if n_known else "minimum (head-count unknown)"}


class ResourceAgent:
    name = "Resource Allocation Agent"

    def run(self, ex: dict, severity: str, location_source: str, confidence: float, trace: AgentTrace) -> dict:
        result, _ = run_with_fallback(
            self.name, trace, None, lambda: recommend(ex, severity, location_source, confidence),
            summarize=lambda r: {"items": [f"{i['quantity']} x {i['type']}" for i in r["items"]]},
        )
        return result


resource_agent = ResourceAgent()
