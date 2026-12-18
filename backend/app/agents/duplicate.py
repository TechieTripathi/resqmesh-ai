"""Duplicate Detection Agent.

Scores a new incident against recent incidents using three signals:
  * semantic similarity - Gemini multilingual embeddings (Hindi and English reports of the same event match);
                          falls back to token + structured-fact similarity offline
  * place              - GPS distance, or same gazetteer locality
  * time               - within DUP_TIME_WINDOW_H hours
A match only SUGGESTS a group; every report stays visible and an operator can detach it.
"""
from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Any, Optional

from .. import gemini_client as gem
from ..config import settings
from ..geo import haversine_km
from .base import AgentTrace, run_with_fallback
from .extraction import numbers_mentioned

THRESHOLD = settings.dup_threshold
# Cosine similarity of gemini-embedding-001 vectors is rescaled from [EMB_LO, EMB_HI] to [0, 1].
# Calibrate on your own data: same-incident pairs typically sit near the top of this band.
EMB_LO, EMB_HI = 0.78, 0.95


def embedding_text(ex: dict[str, Any], location_match: Optional[str]) -> str:
    # Location is deliberately left out: place is scored separately (GPS / locality), so two different
    # emergencies in the same neighbourhood do not look alike just because they share a name.
    parts = [ex.get("summary") or "", ex.get("translation_en") or ""]
    if ex.get("hazards"):
        parts.append("Hazards: " + ", ".join(ex["hazards"]))
    if ex.get("vulnerable_groups"):
        parts.append("Vulnerable: " + ", ".join(ex["vulnerable_groups"]))
    if ex.get("people_affected") is not None:
        parts.append(f"People: {ex['people_affected']}")
    return " | ".join(p for p in parts if p)


def compute_embedding(ex: dict[str, Any], location_match: Optional[str], trace: AgentTrace, use_ai: bool) -> Optional[list[float]]:
    if not (use_ai and gem.is_configured()):
        return None
    try:
        return gem.embed([embedding_text(ex, location_match)])[0]
    except gem.GeminiError as err:
        trace.add("Duplicate Detection Agent", "fallback", "warn", 0, note=f"embedding failed: {str(err)[:100]}")
        return None


def _cos(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _tokens(s: str) -> set[str]:
    return {t for t in re.findall(r"[\w\u0900-\u097F]+", (s or "").lower()) if len(t) > 2}


def _jac(a, b) -> float:
    a, b = set(a or []), set(b or [])
    if not a and not b:
        return 0.5  # both empty: neutral
    return len(a & b) / len(a | b)


def _concepts(inc: dict) -> set[str]:
    """Language-independent fingerprint: extracted facts + numbers written in the report."""
    ex = inc["extraction"] or {}
    c = {f"h:{h}" for h in ex.get("hazards") or []} | {f"v:{v}" for v in ex.get("vulnerable_groups") or []}
    c |= {f"n:{n}" for n in ex.get("needs") or []}
    if ex.get("water_level") not in (None, "unknown", "none"):
        c.add(f"w:{ex['water_level']}")
    c |= {f"#:{n}" for n in numbers_mentioned(inc.get("_text", ""))}
    return c


def _fact_sim(a: dict, b: dict) -> float:
    ca, cb = _concepts(a), _concepts(b)
    if not ca or not cb:
        return 0.0
    return len(ca & cb) / len(ca | cb)


def _parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _pair_score(new: dict, old: dict) -> Optional[dict]:
    # --- time
    gap_h = abs((_parse(new["submitted_at"]) - _parse(old["submitted_at"])).total_seconds()) / 3600
    if gap_h > settings.dup_time_window_h:
        return None
    time_score = 1 - gap_h / settings.dup_time_window_h

    # --- place
    dist = None
    if new.get("lat") is not None and old.get("lat") is not None:
        dist = haversine_km(new["lat"], new["lng"], old["lat"], old["lng"])
        if new["location_source"] == "gps" and old["location_source"] == "gps":
            if dist > settings.dup_max_distance_km:
                return None
            geo_score = 1 - dist / settings.dup_max_distance_km
        else:  # at least one is a locality centroid: compare localities
            if new.get("location_match") and new.get("location_match") == old.get("location_match"):
                geo_score = 0.85
            elif dist > settings.dup_max_distance_km * 1.5:
                return None
            else:
                geo_score = 0.5
    else:
        geo_score = 0.35  # unknown place: allowed but weak

    # --- meaning
    facts = _fact_sim(new, old)
    core = {c for c in _concepts(new) & _concepts(old) if c[:2] in ("h:", "v:", "w:")}
    if not core:  # no shared hazard / vulnerable group / water level: not the same emergency
        return None
    if new.get("embedding") and old.get("embedding"):
        cos = _cos(new["embedding"], old["embedding"])
        emb = max(0.0, min(1.0, (cos - EMB_LO) / (EMB_HI - EMB_LO)))
        sim = 0.7 * emb + 0.3 * facts
        method = "gemini-embedding+facts"
        raw_sim = round(cos, 3)
    else:
        lex = _jac(_tokens(new["_text"]), _tokens(old["_text"]))
        sim = 0.75 * facts + 0.25 * lex
        method = "facts+tokens"
        raw_sim = round(sim, 3)

    score = 0.5 * sim + 0.3 * geo_score + 0.2 * time_score
    return {
        "matched_incident": old["id"],
        "score": round(score, 3),
        "similarity": raw_sim,
        "fact_overlap": round(facts, 3),
        "method": method,
        "distance_km": round(dist, 2) if dist is not None else None,
        "time_gap_h": round(gap_h, 2),
        "same_locality": bool(new.get("location_match") and new.get("location_match") == old.get("location_match")),
    }


class DuplicateAgent:
    name = "Duplicate Detection Agent"

    def run(self, new: dict, candidates: list[dict], trace: AgentTrace) -> dict:
        def rules():
            scored = [s for c in candidates if c["id"] != new["id"] for s in [_pair_score(new, c)] if s]
            scored.sort(key=lambda s: -s["score"])
            best = scored[0] if scored else None
            return {
                "is_duplicate": bool(best and best["score"] >= THRESHOLD),
                "best": best,
                "top_candidates": scored[:3],
                "threshold": THRESHOLD,
            }

        result, _ = run_with_fallback(
            self.name, trace, None, rules,
            summarize=lambda r: {"is_duplicate": r["is_duplicate"],
                                 "best_score": r["best"]["score"] if r["best"] else None,
                                 "method": r["best"]["method"] if r["best"] else None},
        )
        return result


duplicate_agent = DuplicateAgent()
