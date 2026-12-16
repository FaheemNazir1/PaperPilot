"""
Shared Gemini generation helper for PaperPilot 2.0 services.

Reuses the Research Mentor's key/client/model/error handling (`backend.chat.llm`)
so all backend AI features share one configured model, timeout, and error redaction policy.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, Optional

from backend.chat import llm

logger = logging.getLogger(__name__)


def is_available() -> bool:
    return llm.is_configured()


def active_model_label() -> str:
    return llm.model_name()


def generate_json(
    system_instruction: str,
    prompt: str,
    *,
    temperature: float = 0.15,
    max_output_tokens: int = 8192,
) -> Optional[Dict[str, Any]]:
    """
    Calls Gemini requesting structured JSON output.
    Returns parsed dict on success, or None if Gemini is not configured or returns unparseable text.
    """
    key = llm._api_key()
    if not key:
        return None

    try:
        from google.genai import types
    except ImportError:
        return None

    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        temperature=temperature,
        max_output_tokens=max_output_tokens,
        response_mime_type="application/json",
    )

    for model in llm._models_to_try():
        try:
            response = llm._get_client(key).models.generate_content(
                model=model,
                contents=prompt,
                config=config,
            )
            raw = llm.extract_text(response, model)
            parsed = _parse_json_payload(raw)
            if parsed is not None:
                llm._used_model.set(model)
                return parsed
            logger.warning("Gemini returned non-JSON output for model %s (len=%d)", model, len(raw))
            return None
        except llm.LlmUnavailable as exc:
            logger.warning("Gemini unavailable (%s) for model %s: %s", exc.kind, model, exc)
            if exc.kind in llm._FALLBACK_KINDS and model != llm._models_to_try()[-1]:
                continue
            return None
        except Exception as exc:  # noqa: BLE001
            failure = llm.to_unavailable(exc, model)
            if failure.kind in llm._FALLBACK_KINDS and model != llm._models_to_try()[-1]:
                continue
            return None
    return None


def _parse_json_payload(raw: str) -> Optional[Dict[str, Any]]:
    text = (raw or "").strip()
    if not text:
        return None
    # Strip markdown code fences if present
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            return None
        try:
            obj = json.loads(match.group(0))
            return obj if isinstance(obj, dict) else None
        except json.JSONDecodeError:
            return None
