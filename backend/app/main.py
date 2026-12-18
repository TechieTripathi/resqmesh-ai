"""RESQMESH AI - FastAPI entrypoint (API + static dashboard)."""
from __future__ import annotations

import logging
import mimetypes
import secrets
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import db, gemini_client, geo, services
from .agents.severity import LEVELS
from .config import settings
from .orchestrator import JOB, process_report, start_reanalysis
from .schemas import OverrideRequest, SitrepRequest

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("resqmesh")

ALLOWED_MIME_PREFIXES = ("image/", "audio/", "video/")
ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".mp3", ".wav", ".m4a", ".ogg", ".oga", ".opus", ".webm",
               ".aac", ".flac", ".mp4", ".mov", ".3gp"}


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()
    services.seed_inventory()
    if settings.seed_on_start:
        n = services.seed_sample_data()
        if n:
            log.info("Seeded %s simulated reports", n)
    st = gemini_client.status()
    log.info("Gemini configured=%s model=%s", st["configured"], st["model"])
    yield


app = FastAPI(title="RESQMESH AI", version="0.1.0", lifespan=lifespan,
              description="Multi-agent disaster response intelligence. AI output is advisory; humans decide.")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])


# --------------------------------------------------------------------------- meta
@app.get("/api/health")
def health():
    return {"ok": True, "ai": gemini_client.status(), "data_label": services.data_label(), "job": JOB}


@app.get("/api/config")
def config():
    return {
        "map_center": geo.DEMO_CENTER,
        "gazetteer": [{"name": g["name"], "lat": g["lat"], "lng": g["lng"]} for g in geo.GAZETTEER],
        "severity_thresholds": {lvl: cut for cut, lvl in LEVELS},
        "max_upload_mb": settings.max_upload_mb,
        "statuses": ["new", "verified", "resources_approved", "in_progress", "resolved", "false_report"],
    }


# --------------------------------------------------------------------------- intake
@app.post("/api/reports")
def submit_report(
    text: str = Form(""),
    source: str = Form("web_upload"),
    lat: Optional[float] = Form(None),
    lng: Optional[float] = Form(None),
    location_hint: Optional[str] = Form(None),
    contact: Optional[str] = Form(None),
    submitted_at: Optional[str] = Form(None),
    use_ai: bool = Form(True),
    file: Optional[UploadFile] = File(None),
):
    text = (text or "").strip()
    if not text and (file is None or not file.filename):
        raise HTTPException(400, "Provide report text and/or a media file.")
    if (lat is None) != (lng is None):
        raise HTTPException(400, "Provide both lat and lng, or neither.")
    if lat is not None and not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise HTTPException(400, "Invalid coordinates.")
    if len(text) > 5000:
        raise HTTPException(400, "Text too long (max 5000 characters).")

    ts = db.now_iso()
    if submitted_at:
        try:
            ts = datetime.fromisoformat(submitted_at.replace("Z", "+00:00")).isoformat(timespec="seconds")
        except ValueError:
            raise HTTPException(400, "submitted_at must be ISO-8601")

    rid = services.next_report_id()
    media_path = media_mime = media_name = None
    modality = "text"
    if file is not None and file.filename:
        ext = Path(file.filename).suffix.lower()
        mime = file.content_type or mimetypes.guess_type(file.filename)[0] or ""
        if ext not in ALLOWED_EXT or not mime.startswith(ALLOWED_MIME_PREFIXES):
            raise HTTPException(415, f"Unsupported file type {mime or ext}. Use image, audio or short video.")
        data = file.file.read(settings.max_upload_mb * 1024 * 1024 + 1)
        if len(data) > settings.max_upload_mb * 1024 * 1024:
            raise HTTPException(413, f"File larger than {settings.max_upload_mb} MB.")
        if not data:
            raise HTTPException(400, "Empty file.")
        media_name = Path(file.filename).name[:120]
        media_path = f"{rid}-{secrets.token_hex(4)}{ext}"
        (settings.upload_dir / media_path).write_bytes(data)
        media_mime = mime
        modality = mime.split("/")[0]

    db.execute(
        "INSERT INTO reports (id, source, modality, raw_text, media_path, media_mime, media_name, reporter_lat, reporter_lng, "
        "location_hint, reporter_contact, submitted_at, received_at, is_simulated) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,0)",
        (rid, source[:40], modality, text or None, media_path, media_mime, media_name, lat, lng,
         (location_hint or None), (contact or None), ts, db.now_iso()),
    )
    try:
        inc = process_report(rid, use_ai=use_ai)
    except Exception as err:  # the report itself is already safely stored
        log.exception("pipeline failed for %s", rid)
        raise HTTPException(500, f"Report {rid} stored, but analysis failed: {type(err).__name__}")
    return services.get_incident(inc["id"])


# --------------------------------------------------------------------------- incidents
@app.get("/api/incidents")
def incidents(severity: Optional[str] = Query(None), status: Optional[str] = Query(None)):
    return services.list_incidents(severity, status)


@app.get("/api/incidents/{inc_id}")
def incident(inc_id: str):
    inc = services.get_incident(inc_id)
    if not inc:
        raise HTTPException(404, "Incident not found")
    return inc


@app.patch("/api/incidents/{inc_id}")
def override(inc_id: str, req: OverrideRequest):
    inc = services.apply_override(inc_id, req)
    if not inc:
        raise HTTPException(404, "Incident not found")
    return inc


@app.post("/api/incidents/{inc_id}/reanalyze")
def reanalyze_one(inc_id: str, use_ai: bool = True):
    inc = db.query_one("SELECT report_id FROM incidents WHERE id = ?", (inc_id,))
    if not inc:
        raise HTTPException(404, "Incident not found")
    process_report(inc["report_id"], use_ai=use_ai)
    db.audit(inc_id, "operator", "reanalyze", reason=f"use_ai={use_ai}")
    return services.get_incident(inc_id)


# --------------------------------------------------------------------------- dashboard read models
@app.get("/api/stats")
def stats():
    return services.stats()


@app.get("/api/duplicates")
def duplicates():
    return services.duplicate_groups()


@app.get("/api/resources")
def resources():
    return services.resource_overview()


@app.get("/api/areas")
def areas():
    return services.areas()


@app.get("/api/audit")
def audit(limit: int = 50):
    return db.query("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (min(limit, 500),))


# --------------------------------------------------------------------------- situation report
@app.post("/api/sitrep")
def sitrep(req: SitrepRequest = SitrepRequest()):
    return services.generate_sitrep(req.use_ai)


@app.get("/api/sitrep/latest")
def sitrep_latest():
    return services.latest_sitrep() or JSONResponse({"detail": "No situation report yet"}, status_code=404)


# --------------------------------------------------------------------------- batch jobs / demo
@app.post("/api/reanalyze")
def reanalyze(use_ai: bool = True):
    if use_ai and not gemini_client.is_configured():
        raise HTTPException(400, "GEMINI_API_KEY is not configured on the server.")
    started = start_reanalysis(use_ai)
    return {"started": started, "job": JOB}


@app.get("/api/reanalyze/status")
def reanalyze_status():
    return JOB


@app.post("/api/demo/reset")
def demo_reset():
    if JOB["running"]:
        raise HTTPException(409, "Re-analysis running; try again when it finishes.")
    n = services.reset_demo()
    return {"reseeded": n}


# --------------------------------------------------------------------------- static: uploaded media + built dashboard
app.mount("/media", StaticFiles(directory=settings.upload_dir), name="media")

_dist = settings.frontend_dist
if _dist.exists():
    app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(404)
        candidate = (_dist / full_path).resolve()
        if full_path and candidate.is_file() and _dist.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(_dist / "index.html")
