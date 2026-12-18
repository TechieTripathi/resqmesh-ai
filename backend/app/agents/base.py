"""Shared agent plumbing: a trace entry per agent run, and Gemini-or-fallback execution."""
from __future__ import annotations

import logging
import time
from typing import Any, Callable

from ..gemini_client import GeminiError, is_configured

log = logging.getLogger("resqmesh.agents")


class AgentTrace(list):
    """Ordered list of trace entries shown in the dashboard's agent timeline."""

    def add(self, agent: str, mode: str, status: str, ms: int, note: str = "", output: Any = None) -> None:
        self.append({"agent": agent, "mode": mode, "status": status, "ms": ms, "note": note, "output": output})


def run_with_fallback(
    agent: str,
    trace: AgentTrace,
    gemini_fn: Callable[[], Any] | None,
    fallback_fn: Callable[[], Any],
    use_ai: bool = True,
    summarize: Callable[[Any], Any] | None = None,
) -> tuple[Any, str]:
    """Run the Gemini implementation; on any failure run the rule-based fallback.

    Returns (result, mode) where mode is "gemini" or "fallback".
    """
    t0 = time.perf_counter()
    if gemini_fn is not None and use_ai and is_configured():
        try:
            result = gemini_fn()
            ms = int((time.perf_counter() - t0) * 1000)
            trace.add(agent, "gemini", "ok", ms, output=summarize(result) if summarize else None)
            return result, "gemini"
        except GeminiError as err:
            note = f"Gemini unavailable, used rule-based fallback ({str(err)[:120]})"
        except Exception as err:  # defensive: never let one agent kill the pipeline
            log.exception("Agent %s crashed in Gemini mode", agent)
            note = f"Agent error, used rule-based fallback ({type(err).__name__})"
    elif gemini_fn is None:
        note = "rule-based agent"
    elif not is_configured():
        note = "GEMINI_API_KEY not set: rule-based fallback"
    else:
        note = "AI disabled for this run: rule-based fallback"

    t1 = time.perf_counter()
    result = fallback_fn()
    ms = int((time.perf_counter() - t1) * 1000)
    mode = "rules" if gemini_fn is None else "fallback"
    trace.add(agent, mode, "ok", ms, note=note, output=summarize(result) if summarize else None)
    return result, mode
