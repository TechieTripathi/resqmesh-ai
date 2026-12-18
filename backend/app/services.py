"""Read models for the dashboard, operator overrides, situation reports and demo seeding."""
from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from . import db
from .agents.base import AgentTrace
from .agents.communication import communication_agent, ist_now
from .agents.resources import DEFAULT_INVENTORY
from .config import settings
from .orchestrator import process_report, rescore_group
from .schemas import OverrideRequest

log = logging.getLogger("resqmesh.services")

SEV_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}
OPEN_STATUSES = ("new", "verified", "resources_approved", "in_progress")
COMMITTED_STATUSES = ("resources_approved", "in_progress")

INCIDENT_SQL = """
SELECT i.*, r.source, r.modality, r.raw_text, r.media_path, r.media_mime, r.media_name, r.reporter_lat, r.reporter_lng,
       r.location_hint, r.submitted_at, r.received_at, r.is_simulated
FROM incidents i JOIN reports r ON r.id = i.report_id
"""


def _shape(row: dict) -> dict:
    row.pop("embedding", None)
    row["effective_severity"] = row.get("operator_severity") or row.get("severity") or "low"
    row["is_simulated"] = bool(row.get("is_simulated"))
    row["media_url"] = f"/media/{row['media_path']}" if row.get("media_path") else None
    return row


def list_incidents(severity: Optional[str] = None, status: Optional[str] = None) -> list[dict]:
    rows = [_shape(r) for r in db.query(INCIDENT_SQL)]
    if severity:
        rows = [r for r in rows if r["effective_severity"] == severity]
    if status:
        rows = [r for r in rows if r["status"] == status]
    rows.sort(key=lambda r: (r["status"] in ("resolved", "false_report"), SEV_RANK.get(r["effective_severity"], 9),
                             -(r.get("severity_score") or 0), r["submitted_at"]))
    return rows


def get_incident(inc_id: str) -> Optional[dict]:
    row = db.query_one(INCIDENT_SQL + " WHERE i.id = ?", (inc_id,))
    if not row:
        return None
    inc = _shape(row)
    inc["audit"] = db.query("SELECT * FROM audit_log WHERE incident_id = ? ORDER BY id DESC", (inc_id,))
    if inc.get("duplicate_group"):
        inc["group_members"] = [
            {k: m[k] for k in ("id", "summary", "effective_severity", "submitted_at", "duplicate_score", "source", "modality")}
            for m in (_shape(x) for x in db.query(INCIDENT_SQL + " WHERE i.duplicate_group = ? ORDER BY r.submitted_at",
                                                    (inc["duplicate_group"],)))
        ]
    return inc


def _units(rows: list[dict]) -> list[list[dict]]:
    """Unique real-world incidents: a duplicate group counts once."""
    groups: dict[str, list[dict]] = defaultdict(list)
    singles = []
    for r in rows:
        if r.get("duplicate_group"):
            groups[r["duplicate_group"]].append(r)
        else:
            singles.append([r])
    return list(groups.values()) + singles


def _unit_severity(unit: list[dict]) -> str:
    return min((m["effective_severity"] for m in unit), key=lambda s: SEV_RANK.get(s, 9))


def stats() -> dict[str, Any]:
    rows = list_incidents()
    active = [r for r in rows if r["status"] != "false_report"]
    units = _units(active)
    open_units = [u for u in units if any(m["status"] in OPEN_STATUSES for m in u)]
    by_sev = {k: 0 for k in SEV_RANK}
    for u in open_units:
        by_sev[_unit_severity(u)] += 1
    by_status: dict[str, int] = defaultdict(int)
    for r in rows:
        by_status[r["status"]] += 1
    modes: dict[str, int] = defaultdict(int)
    for r in rows:
        modes[r.get("ai_mode") or "unknown"] += 1
    groups = {r["duplicate_group"] for r in active if r.get("duplicate_group")}
    grouped = sum(1 for r in active if r.get("duplicate_group"))
    return {
        "reports": len(rows),
        "unique_incidents": len(units),
        "open_incidents": len(open_units),
        "by_severity": by_sev,
        "by_status": dict(by_status),
        "duplicate_groups": len(groups),
        "duplicates_merged": grouped - len(groups),
        "awaiting_review": by_status.get("new", 0),
        "unverified_locations": sum(1 for r in active if r.get("location_source") == "unverified"),
        "overrides": sum(1 for r in rows if r.get("operator_severity")),
        "simulated": sum(1 for r in rows if r["is_simulated"]),
        "real": sum(1 for r in rows if not r["is_simulated"]),
        "ai_modes": dict(modes),
        "by_modality": {m: sum(1 for r in rows if r["modality"] == m) for m in {r["modality"] for r in rows}},
    }


def duplicate_groups() -> list[dict]:
    rows = [r for r in list_incidents() if r.get("duplicate_group")]
    out = []
    for gid, members in sorted(_group_by(rows).items()):
        members.sort(key=lambda m: m["submitted_at"])
        out.append({
            "group": gid,
            "severity": _unit_severity(members),
            "locality": next((m["location_match"] for m in members if m.get("location_match")), None),
            "size": len(members),
            "first_seen": members[0]["submitted_at"],
            "last_seen": members[-1]["submitted_at"],
            "languages": sorted({(m.get("extraction") or {}).get("language", "?") for m in members}),
            "members": [{k: m.get(k) for k in ("id", "summary", "effective_severity", "submitted_at", "duplicate_score",
                                                "duplicate_of", "source", "modality", "raw_text", "status", "is_simulated",
                                                "duplicate_evidence")} for m in members],
        })
    out.sort(key=lambda g: (SEV_RANK.get(g["severity"], 9), -g["size"]))
    return out


def _group_by(rows):
    g: dict[str, list] = defaultdict(list)
    for r in rows:
        g[r["duplicate_group"]].append(r)
    return g


def resource_overview() -> list[dict]:
    inv = db.query("SELECT * FROM resources ORDER BY rowid")
    rows = [r for r in list_incidents() if r["status"] != "false_report"]
    committed: dict[str, int] = defaultdict(int)
    for r in rows:
        if r["status"] in COMMITTED_STATUSES:
            for it in r.get("approved_resources") or []:
                committed[it["type"]] += it["quantity"]
    recommended: dict[str, int] = defaultdict(int)
    incidents_needing: dict[str, int] = defaultdict(int)
    for unit in _units([r for r in rows if r["status"] in ("new", "verified")]):
        per_type: dict[str, int] = {}
        for m in unit:
            for it in m.get("recommended_resources") or []:
                per_type[it["type"]] = max(per_type.get(it["type"], 0), it["quantity"])
        for t, q in per_type.items():
            recommended[t] += q
            incidents_needing[t] += 1
    out = []
    for r in inv:
        available = r["total"] - committed[r["type"]]
        out.append({**r, "committed": committed[r["type"]], "available": available, "recommended": recommended[r["type"]],
                    "incidents": incidents_needing[r["type"]], "shortfall": max(0, recommended[r["type"]] - available)})
    return out


def areas() -> list[dict]:
    rows = [r for r in list_incidents() if r["status"] in OPEN_STATUSES]
    agg: dict[str, dict] = {}
    for unit in _units(rows):
        name = next((m["location_match"] for m in unit if m.get("location_match")), None) or "Unverified location"
        a = agg.setdefault(name, {"area": name, "incidents": 0, "critical": 0, "high": 0, "medium": 0, "low": 0, "people_stated": 0})
        a["incidents"] += 1
        a[_unit_severity(unit)] += 1
        counts = [(m.get("extraction") or {}).get("people_affected") for m in unit]
        counts = [c for c in counts if c is not None]
        if counts:
            a["people_stated"] += max(counts)
    return sorted(agg.values(), key=lambda a: (-a["critical"], -a["high"], -a["incidents"]))


def data_label() -> str:
    s = db.query_one("SELECT SUM(is_simulated) AS sim, COUNT(*) AS n FROM reports") or {"sim": 0, "n": 0}
    sim, n = s["sim"] or 0, s["n"] or 0
    if n and sim == n:
        return "SIMULATED demo data (Patna flood exercise)"
    if sim:
        return f"MIXED: {sim} SIMULATED + {n - sim} real reports"
    return "Real reports"


def board() -> dict[str, Any]:
    rows = list_incidents()
    units = _units([r for r in rows if r["status"] in OPEN_STATUSES])
    units.sort(key=lambda u: (SEV_RANK[_unit_severity(u)], -max(m.get("severity_score") or 0 for m in u)))
    top = []
    for u in units[:8]:
        lead = max(u, key=lambda m: m.get("severity_score") or 0)
        ex = lead.get("extraction") or {}
        top.append({
            "id": lead["id"], "severity": _unit_severity(u), "place": lead.get("location_match"),
            "location_status": lead.get("location_source"), "summary": lead.get("summary"), "summary_hi": lead.get("summary_hi"),
            "people": ex.get("people_affected"), "vulnerable": ex.get("vulnerable_groups"), "hazards": ex.get("hazards"),
            "reports_in_group": len(u), "status": lead["status"], "confidence": lead.get("confidence"),
        })
    return {
        "generated_at_ist": ist_now(),
        "data_label": data_label(),
        "stats": stats(),
        "top_incidents": top,
        "areas": areas(),
        "resources": [{k: r[k] for k in ("type", "label", "label_hi", "unit", "total", "available", "recommended", "shortfall")}
                      for r in resource_overview()],
    }


def generate_sitrep(use_ai: bool = True) -> dict[str, Any]:
    b = board()
    trace = AgentTrace()
    rep, mode = communication_agent.run(b, trace, use_ai)
    now = db.now_iso()
    db.execute("INSERT INTO sitreps (created_at, mode, english, hindi, stats) VALUES (?,?,?,?,?)",
               (now, mode, rep.english, rep.hindi, db.dumps(b["stats"])))
    return {"created_at": now, "mode": mode, "english": rep.english, "hindi": rep.hindi, "trace": trace,
            "data_label": b["data_label"]}


def latest_sitrep() -> Optional[dict]:
    return db.query_one("SELECT * FROM sitreps ORDER BY id DESC LIMIT 1")


# --------------------------------------------------------------------------- operator actions
def apply_override(inc_id: str, req: OverrideRequest) -> Optional[dict]:
    inc = db.query_one("SELECT * FROM incidents WHERE id = ?", (inc_id,))
    if not inc:
        return None
    now = db.now_iso()
    regroup: set[str] = set()

    if req.severity is not None and req.severity != (inc["operator_severity"] or inc["severity"]):
        db.execute("UPDATE incidents SET operator_severity = ?, updated_at = ? WHERE id = ?", (req.severity, now, inc_id))
        db.audit(inc_id, req.operator, "override_severity", inc["operator_severity"] or inc["severity"], req.severity, req.reason)

    approve = req.approve_resources or req.status == "resources_approved"
    if req.status is not None and req.status != inc["status"]:
        db.execute("UPDATE incidents SET status = ?, updated_at = ? WHERE id = ?", (req.status, now, inc_id))
        db.audit(inc_id, req.operator, "change_status", inc["status"], req.status, req.reason)
    if approve:
        db.execute("UPDATE incidents SET approved_resources = recommended_resources, status = "
                   "CASE WHEN status IN ('new','verified') THEN 'resources_approved' ELSE status END, updated_at = ? "
                   "WHERE id = ?", (now, inc_id))
        db.audit(inc_id, req.operator, "approve_resources", None, inc["recommended_resources"], req.reason)

    if req.duplicate_group is not None:
        new_group = req.duplicate_group.strip() or None
        if new_group != inc["duplicate_group"]:
            db.execute("UPDATE incidents SET duplicate_group = ?, duplicate_of = NULL, group_locked = 1, updated_at = ? WHERE id = ?",
                       (new_group, now, inc_id))
            db.audit(inc_id, req.operator, "change_group", inc["duplicate_group"], new_group, req.reason)
            regroup |= {g for g in (inc["duplicate_group"], new_group) if g}

    db.execute("UPDATE incidents SET operator_note = ? WHERE id = ?", (req.reason, inc_id))
    for g in regroup:
        _cleanup_group(g)
    return get_incident(inc_id)


def _cleanup_group(group: str) -> None:
    members = db.query("SELECT id FROM incidents WHERE duplicate_group = ?", (group,))
    if len(members) == 1:  # a group of one is not a group
        db.execute("UPDATE incidents SET duplicate_group = NULL, duplicate_of = NULL WHERE duplicate_group = ?", (group,))
        rescore_single = members[0]["id"]
        row = db.query_one("SELECT duplicate_group FROM incidents WHERE id = ?", (rescore_single,))
        if row and row["duplicate_group"] is None:
            from .agents.severity import assess
            m = db.query_one(INCIDENT_SQL + " WHERE i.id = ?", (rescore_single,))
            sev = assess(m["extraction"] or {}, has_media=bool(m.get("media_path")), corroborating_reports=0,
                         location_source=m["location_source"] or "unverified")
            db.execute("UPDATE incidents SET severity=?, severity_score=?, severity_factors=?, confidence=?, reasoning=? WHERE id=?",
                       (sev["severity"], sev["score"], db.dumps(sev["factors"]), sev["confidence"], sev["reasoning"], rescore_single))
    elif members:
        rescore_group(group)


# --------------------------------------------------------------------------- seeding
def seed_inventory() -> None:
    if db.query_one("SELECT COUNT(*) AS n FROM resources")["n"]:
        return
    with db.tx() as conn:
        conn.executemany("INSERT INTO resources (type, label, label_hi, unit, total, available) VALUES (?,?,?,?,?,?)",
                         [(t, l, lh, u, n, n) for t, l, lh, u, n in DEFAULT_INVENTORY])


def next_report_id() -> str:
    row = db.query_one("SELECT id FROM reports ORDER BY CAST(SUBSTR(id, 3) AS INTEGER) DESC LIMIT 1")
    n = int(row["id"][2:]) + 1 if row else 1
    return f"R-{n:04d}"


def seed_sample_data(force: bool = False) -> int:
    """Insert the simulated Patna flood dataset (timestamps anchored to 'now') and process it offline."""
    seed_inventory()
    if not force and db.query_one("SELECT COUNT(*) AS n FROM reports")["n"]:
        return 0
    data = json.loads(settings.sample_data_path.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    ids = []
    for item in sorted(data["reports"], key=lambda r: -r["minutes_ago"]):
        rid = next_report_id()
        submitted = (now - timedelta(minutes=item["minutes_ago"])).isoformat(timespec="seconds")
        db.execute(
            "INSERT INTO reports (id, source, modality, raw_text, reporter_lat, reporter_lng, location_hint, reporter_contact, "
            "submitted_at, received_at, is_simulated) VALUES (?,?,?,?,?,?,?,?,?,?,1)",
            (rid, item["source"], item["modality"], item["text"], item.get("lat"), item.get("lng"), item.get("location_hint"),
             item.get("contact"), submitted, db.now_iso()),
        )
        ids.append(rid)
    for rid in ids:  # offline rules first: dashboard is populated instantly, no API quota used
        try:
            process_report(rid, use_ai=False, replay=True)
        except Exception:
            log.exception("seed processing failed for %s", rid)
    db.audit(None, "system", "seed_sample_data", after={"reports": len(ids)})
    return len(ids)


def reset_demo() -> int:
    with db.tx() as conn:
        for t in ("incidents", "reports", "audit_log", "sitreps", "resources"):
            conn.execute(f"DELETE FROM {t}")
    for f in settings.upload_dir.glob("*"):
        if f.is_file():
            f.unlink()
    return seed_sample_data(force=True)
