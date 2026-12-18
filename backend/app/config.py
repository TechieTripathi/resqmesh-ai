"""Runtime configuration, read from environment variables (and an optional .env file)."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent

# .env next to the backend or at the project root; real env vars win.
load_dotenv(BACKEND_DIR / ".env", override=False)
load_dotenv(PROJECT_DIR / ".env", override=False)


def _bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


class Settings:
    gemini_api_key: str | None = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or None
    # Vertex AI mode: no API key; uses the runtime service account (Cloud Run) or local ADC.
    use_vertex: bool = _bool("GOOGLE_GENAI_USE_VERTEXAI", False)
    gcp_project: str | None = os.getenv("GOOGLE_CLOUD_PROJECT") or None
    gcp_location: str = os.getenv("GOOGLE_CLOUD_LOCATION", "global")
    # Embedding models are regional on Vertex AI (not on the global endpoint).
    gcp_embed_location: str = os.getenv("GEMINI_EMBED_LOCATION", "us-central1")
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
    # Tried in order if the configured model is unavailable (404) for this key.
    gemini_fallback_models: list[str] = [
        m.strip()
        for m in os.getenv("GEMINI_FALLBACK_MODELS", "gemini-3-flash-preview,gemini-3.1-flash-lite,gemini-2.5-flash").split(",")
        if m.strip()
    ]
    gemini_embed_model: str = os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001")
    gemini_timeout_s: float = float(os.getenv("GEMINI_TIMEOUT_S", "60"))

    database_path: Path = Path(os.getenv("DATABASE_PATH", str(BACKEND_DIR / "data" / "resqmesh.db")))
    upload_dir: Path = Path(os.getenv("UPLOAD_DIR", str(BACKEND_DIR / "data" / "uploads")))
    sample_data_path: Path = BACKEND_DIR / "data" / "sample_reports.json"
    seed_on_start: bool = _bool("SEED_ON_START", True)
    max_upload_mb: int = int(os.getenv("MAX_UPLOAD_MB", "20"))
    cors_origins: list[str] = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]
    frontend_dist: Path = Path(os.getenv("FRONTEND_DIST", str(PROJECT_DIR / "frontend" / "dist")))

    # Duplicate detection window
    dup_time_window_h: float = float(os.getenv("DUP_TIME_WINDOW_H", "8"))
    dup_threshold: float = float(os.getenv("DUP_THRESHOLD", "0.6"))
    dup_max_distance_km: float = float(os.getenv("DUP_MAX_DISTANCE_KM", "1.5"))


settings = Settings()
settings.upload_dir.mkdir(parents=True, exist_ok=True)
settings.database_path.parent.mkdir(parents=True, exist_ok=True)
