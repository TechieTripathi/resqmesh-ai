"""Central orchestrator: routes a report through the agents and stores the resulting incident.

  report ─► perception (Text / Vision / Audio, by modality) ─► merge ─► geo-resolve (GPS or gazetteer only)
         ─► Duplicate Detection ─► Severity Assessment ─► Resource Allocation ─► incident (+ agent trace)

The Communication Agent runs on demand over the whole board (see services.generate_sitrep).
"""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any, Optional

from . import db, geo
from .agents.base import AgentTrace
from .agents.duplicate import compute_embedding, duplicate_agent
from .agents.extraction import merge
from .agents.perception import audio_agent, text_agent, vision_agent
from .agents.resources import resource_agent
from .agents.severity import severity_agent
from .config import settings

log = logging.getLogger("resqmesh.orchestrator")
_pipeline_lock = threading.Lock()  # keeps duplicate grouping consistent


def incident_id_for(report_id: str) -> str:
    return "INC-" + report_id.split("-", 1)[1] if "-" in report_id else f"INC-{report_id}"


def _read_media(report: dict) -> Optional[bytes]:
    if not report.get("media_path"):
        return None
    path = settings.upload_dir / Path(report["media_path"]).name
    return path.read_bytes() if path.exists() else None


def _candidates(exclude_id: str, before: Optional[str] = None) -> list[dict]:
    sql = """SELECT i.id, i.extraction, i.lat, i.lng, i.location_source, i.location_match, i.embedding, i.summary,
                    i.duplicate_group, r.submitted_at, r.raw_text
             FROM incidents i JOIN reports r ON r.id = i.report_id
             WHERE i.id != ? AND i.status != 'false_report' AND i.group_locked = 0"""
    params: tuple = (exclude_id,)
    if before:  # batch re-analysis replays history in order
        sql += " AND r.submitted_at <= ?"
        params += (before,)
    rows = db.query(sql, params)
    for r in rows:
        r["_text"] = f"{r.get('summary') or ''} {r.get('raw_text') or ''}"
    return rows


def _next_group_id() -> str:
    row = db.query_one("SELECT duplicate_group FROM incidents WHERE duplicate_group LIKE 'DG-%' "
                       "ORDER BY CAST(SUBSTR(duplicate_group, 4) AS INTEGER) DESC LIMIT 1")
    n = int(row["duplicate_group"][3:]) + 1 if row else 1
    return f"DG-{n:02d}"


def _group_size(group: Optional[str]) -> int:
    if not group:
        return 1
    row = db.query_one("SELECT COUNT(*) AS n FROM incidents WHERE duplicate_group = ?", (group,))
    return row["n"] if row else 1


def process_report(report_id: str, use_ai: bool = True, replay: bool = False) -> dict[str, Any]:
    report = db.query_one("SELECT * FROM reports WHERE id = ?", (report_id,))
    if report is None:
        raise KeyError(report_id)

    trace = AgentTrace()
    t_start = time.perf_counter()
    trace.add("Orchestrator", "rules", "ok", 0, note=f"modality={report['modality']}, source={report['source']}")

    # ---------------------------------------------------------------- 1. perception agents
    parts: list[dict] = []
    modes: list[str] = []
    text = (report.get("raw_text") or "").strip()
    mime = report.get("media_mime") or ""
    media = _read_media(report)

    if mime.startswith(("image/", "video/")) and media:
        ex, mode = vision_agent.run(media, mime, text or None, trace, use_ai)
        parts.append(ex), modes.append(mode)
        if text:
            ex, mode = text_agent.run(text, trace, use_ai)
            parts.append(ex), modes.append(mode)
    elif report["modality"] == "audio":
        ex, mode = audio_agent.run(media, mime or None, text or None, trace, use_ai)
        parts.append(ex), modes.append(mode)
    else:
        ex, mode = text_agent.run(text, trace, use_ai)
        parts.append(ex), modes.append(mode)

    extraction = merge(parts)
    ai_mode = "gemini" if all(m == "gemini" for m in modes) else ("fallback" if all(m != "gemini" for m in modes) else "mixed")

    # ---------------------------------------------------------------- 2. location (no fabrication)
    t0 = time.perf_counter()
    loc = geo.resolve(extraction.get("location_text"), text, report.get("reporter_lat"), report.get("reporter_lng"),
                      report.get("location_hint"))
    trace.add("Geo Resolver", "rules", "ok", int((time.perf_counter() - t0) * 1000),
              note={"gps": "reporter GPS used", "gazetteer": f"matched known locality '{loc['location_match']}' (approximate centroid)",
                    "unverified": "no GPS and no known locality: NOT pinned on map"}[loc["location_source"]])

    inc_id = incident_id_for(report_id)
    with _pipeline_lock:
        # ------------------------------------------------------------ 3. duplicate detection
        embedding = compute_embedding(extraction, loc["location_match"], trace, use_ai)
        new = {"id": inc_id, "extraction": extraction, "embedding": embedding, "submitted_at": report["submitted_at"],
               "_text": f"{extraction.get('summary') or ''} {text}", **loc}
        dup = duplicate_agent.run(new, _candidates(inc_id, report["submitted_at"] if replay else None), trace)
        if embedding:
            trace[-1]["note"] = "Gemini multilingual embeddings + distance + time window"
        else:
            trace[-1]["note"] = "token & fact overlap + distance + time window (embeddings unavailable)"

        existing = db.query_one("SELECT * FROM incidents WHERE id = ?", (inc_id,))
        group, dup_of, dup_score = None, None, None
        locked = bool(existing and existing.get("group_locked"))
        if locked:
            dup = {**dup, "is_duplicate": False, "note": "operator fixed the grouping; automatic grouping skipped"}
        if dup["is_duplicate"]:
            best = dup["best"]
            match = db.query_one("SELECT id, duplicate_group FROM incidents WHERE id = ?", (best["matched_incident"],))
            group = match["duplicate_group"] or _next_group_id()
            if not match["duplicate_group"]:
                db.execute("UPDATE incidents SET duplicate_group = ?, updated_at = ? WHERE id = ?", (group, db.now_iso(), match["id"]))
            dup_of, dup_score = match["id"], best["score"]

        corroborating = _group_size(group) if group else 0  # members already in group (excl. this one)

        # ------------------------------------------------------------ 4. severity
        has_media = bool(media)
        sev = severity_agent.run(extraction, has_media=has_media, corroborating_reports=corroborating,
                                 location_source=loc["location_source"], trace=trace)

        # ------------------------------------------------------------ 5. resources
        res = resource_agent.run(extraction, sev["severity"], loc["location_source"], sev["confidence"], trace)

        trace.add("Orchestrator", "rules", "ok", int((time.perf_counter() - t_start) * 1000), note="pipeline complete")

        now = db.now_iso()
        values = {
            "id": inc_id, "report_id": report_id,
            "summary": extraction.get("summary"), "summary_hi": extraction.get("summary_hi"),
            "extraction": db.dumps(extraction),
            "location_text": extraction.get("location_text"),
            "lat": loc["lat"], "lng": loc["lng"], "location_source": loc["location_source"], "location_match": loc["location_match"],
            "severity": sev["severity"], "severity_score": sev["score"], "severity_factors": db.dumps(sev["factors"]),
            "confidence": sev["confidence"], "reasoning": sev["reasoning"],
            "duplicate_group": group, "duplicate_of": dup_of, "duplicate_score": dup_score,
            "duplicate_evidence": db.dumps(dup),
            "recommended_resources": db.dumps(res["items"]), "recommended_actions": db.dumps(res["actions"]),
            "ai_mode": ai_mode, "trace": db.dumps(trace), "embedding": db.dumps(embedding),
            "updated_at": now,
        }
        if existing:  # re-analysis keeps operator decisions (status, overrides, approvals)
            if locked:
                for k in ("duplicate_group", "duplicate_of", "duplicate_score"):
                    values[k] = existing[k]
            sets = ", ".join(f"{k} = :{k}" for k in values if k != "id")
            db.execute(f"UPDATE incidents SET {sets} WHERE id = :id", values)
        else:
            values.update({"status": "new", "created_at": now})
            cols = ", ".join(values)
            db.execute(f"INSERT INTO incidents ({cols}) VALUES ({', '.join(':' + k for k in values)})", values)

        if group:
            rescore_group(group)

    return db.query_one("SELECT * FROM incidents WHERE id = ?", (inc_id,))


def rescore_group(group: str) -> None:
    """When a new report corroborates a group, re-run severity (rules only) for every member."""
    members = db.query("SELECT i.*, r.media_path FROM incidents i JOIN reports r ON r.id = i.report_id "
                       "WHERE duplicate_group = ?", (group,))
    from .agents.severity import assess

    for m in members:
        sev = assess(m["extraction"] or {}, has_media=bool(m.get("media_path")),
                     corroborating_reports=len(members) - 1, location_source=m["location_source"] or "unverified")
        db.execute("UPDATE incidents SET severity = ?, severity_score = ?, severity_factors = ?, confidence = ?, reasoning = ? "
                   "WHERE id = ?", (sev["severity"], sev["score"], db.dumps(sev["factors"]), sev["confidence"], sev["reasoning"], m["id"]))


# -------------------------------------------------------------------------- batch re-analysis job
JOB: dict[str, Any] = {"running": False, "done": 0, "total": 0, "errors": 0, "started_at": None, "finished_at": None, "use_ai": True}


def reanalyze_all(use_ai: bool = True) -> None:
    if JOB["running"]:
        return
    reports = db.query("SELECT id FROM reports ORDER BY submitted_at")
    JOB.update(running=True, done=0, total=len(reports), errors=0, started_at=db.now_iso(), finished_at=None, use_ai=use_ai)
    try:
        # Rebuild duplicate groups from scratch (operator-detached incidents stay detached).
        db.execute("UPDATE incidents SET duplicate_group = NULL, duplicate_of = NULL, duplicate_score = NULL WHERE group_locked = 0")
        for r in reports:
            try:
                process_report(r["id"], use_ai=use_ai, replay=True)
            except Exception:
                log.exception("re-analysis failed for %s", r["id"])
                JOB["errors"] += 1
            JOB["done"] += 1
        db.audit(None, "system", "reanalyze_all", after={"total": JOB["total"], "errors": JOB["errors"], "use_ai": use_ai})
    finally:
        JOB.update(running=False, finished_at=db.now_iso())


def start_reanalysis(use_ai: bool = True) -> bool:
    if JOB["running"]:
        return False
    threading.Thread(target=reanalyze_all, args=(use_ai,), daemon=True).start()
    return True
