"""Thin wrapper around the Google Gen AI SDK (Gemini).

Responsibilities:
  * one shared client, created lazily from GEMINI_API_KEY
  * structured JSON output validated against a Pydantic model
  * one retry, then a clean `GeminiError` so agents can fall back to rules
  * automatic switch to a fallback model name if the configured one is not found
  * health/usage counters for the dashboard
"""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any, Sequence, TypeVar

from pydantic import BaseModel, ValidationError

from .config import settings

log = logging.getLogger("resqmesh.gemini")

T = TypeVar("T", bound=BaseModel)


class GeminiError(RuntimeError):
    """Raised when Gemini is not configured or a call fails after retry."""


class _State:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.client = None
        self.embed_client = None
        self.active_model = settings.gemini_model
        self.calls = 0
        self.failures = 0
        self.last_error: str | None = None
        self.last_error_at: float | None = None
        self.last_ok_at: float | None = None


_state = _State()


def is_configured() -> bool:
    return bool(settings.gemini_api_key) or (settings.use_vertex and bool(settings.gcp_project))


def _client():
    if not is_configured():
        raise GeminiError("Gemini not configured: set GEMINI_API_KEY or GOOGLE_GENAI_USE_VERTEXAI + GOOGLE_CLOUD_PROJECT")
    with _state.lock:
        if _state.client is None:
            from google import genai
            from google.genai import types

            http = types.HttpOptions(timeout=int(settings.gemini_timeout_s * 1000))
            if settings.use_vertex and settings.gcp_project:
                _state.client = genai.Client(vertexai=True, project=settings.gcp_project,
                                             location=settings.gcp_location, http_options=http)
            else:
                _state.client = genai.Client(api_key=settings.gemini_api_key, http_options=http)
        return _state.client


def _embed_client():
    """Vertex AI serves embeddings from a regional endpoint; the Gemini API uses the same client."""
    if not (settings.use_vertex and settings.gcp_project):
        return _client()
    with _state.lock:
        if _state.embed_client is None:
            from google import genai
            from google.genai import types

            _state.embed_client = genai.Client(
                vertexai=True, project=settings.gcp_project, location=settings.gcp_embed_location,
                http_options=types.HttpOptions(timeout=int(settings.gemini_timeout_s * 1000)),
            )
        return _state.embed_client


def status() -> dict[str, Any]:
    recent_failure = (
        _state.last_error_at is not None
        and (_state.last_ok_at is None or _state.last_error_at > _state.last_ok_at)
    )
    if not is_configured():
        mode = "fallback"
    elif recent_failure:
        mode = "degraded"
    else:
        mode = "gemini"
    return {
        "configured": is_configured(),
        "mode": mode,
        "model": _state.active_model,
        "embed_model": settings.gemini_embed_model,
        "backend": "vertex-ai" if (settings.use_vertex and settings.gcp_project) else "gemini-api",
        "calls": _state.calls,
        "failures": _state.failures,
        "last_error": _state.last_error,
    }


def _record_ok() -> None:
    with _state.lock:
        _state.calls += 1
        _state.last_ok_at = time.time()


def _record_fail(err: Exception) -> None:
    with _state.lock:
        _state.calls += 1
        _state.failures += 1
        _state.last_error = f"{type(err).__name__}: {str(err)[:300]}"
        _state.last_error_at = time.time()


def _is_not_found(err: Exception) -> bool:
    text = str(err)
    return "404" in text or "NOT_FOUND" in text or "not found" in text.lower()


def _extract_json(text: str) -> Any:
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    return json.loads(text)


def generate_json(
    contents: Sequence[Any],
    schema: type[T],
    system_instruction: str,
    temperature: float = 0.2,
) -> T:
    """Call Gemini with a response schema and return a validated model instance."""
    from google.genai import types

    client = _client()
    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        temperature=temperature,
        response_mime_type="application/json",
        response_schema=schema,
    )

    candidates = [_state.active_model] + [m for m in settings.gemini_fallback_models if m != _state.active_model]
    last_err: Exception | None = None
    for model in candidates:
        for attempt in range(2):  # one retry per model
            try:
                resp = client.models.generate_content(model=model, contents=list(contents), config=config)
                data = _extract_json(resp.text)
                result = schema.model_validate(data)
                _record_ok()
                if model != _state.active_model:
                    log.warning("Switched Gemini model %s -> %s", _state.active_model, model)
                    _state.active_model = model
                return result
            except (ValidationError, json.JSONDecodeError) as err:
                last_err = err
                log.warning("Gemini returned invalid JSON (attempt %s): %s", attempt + 1, err)
            except Exception as err:  # network, quota, safety, not-found …
                last_err = err
                if _is_not_found(err):
                    log.warning("Gemini model %s not available: %s", model, err)
                    break  # try next model name
                log.warning("Gemini call failed (attempt %s): %s", attempt + 1, err)
                time.sleep(1.5 * (attempt + 1))
        if last_err is not None and not _is_not_found(last_err):
            break  # a real failure (quota, network, safety): don't burn other models
    assert last_err is not None
    _record_fail(last_err)
    raise GeminiError(str(last_err)) from last_err


def embed(texts: list[str]) -> list[list[float]]:
    """Return one embedding vector per text (multilingual, good for Hindi/English matching)."""
    from google.genai import types

    client = _embed_client()
    last_err: Exception | None = None
    for attempt in range(2):
        try:
            resp = client.models.embed_content(
                model=settings.gemini_embed_model,
                contents=texts,
                config=types.EmbedContentConfig(task_type="SEMANTIC_SIMILARITY", output_dimensionality=768),
            )
            vectors = [list(e.values) for e in resp.embeddings]
            _record_ok()
            return vectors
        except Exception as err:
            last_err = err
            log.warning("Gemini embed failed (attempt %s): %s", attempt + 1, err)
            time.sleep(1.0)
    _record_fail(last_err)  # type: ignore[arg-type]
    raise GeminiError(str(last_err)) from last_err


def media_part(data: bytes, mime_type: str):
    from google.genai import types

    return types.Part.from_bytes(data=data, mime_type=mime_type)
