"""Optional LLM polish layer (OpenAI-compatible /chat/completions, temperature 0).

The deterministic draft is always computed first and is the fallback. The LLM may
only *rephrase* it for naturalness: the validator rejects any rewrite that adds a
number not present in the draft, drops the CTA, adds a URL or taboo word, or grows
too long. Any error/timeout -> draft is used unchanged.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from typing import Optional

import httpx

from .config import settings
from .validator import validate_rewrite

log = logging.getLogger("vera.llm")

SYSTEM = """You polish WhatsApp messages written by Vera, magicpin's merchant assistant.
Rewrite the DRAFT so it reads like a sharp, warm human colleague wrote it.
HARD RULES:
- Keep every fact, number, name, date, price and source exactly as given. Add NO new facts or numbers.
- Keep the final call-to-action sentence's meaning and keep it last. One CTA only.
- Keep the language mix of the draft (English / Hinglish / Hindi in Roman script).
- No URLs, no hype words, no greetings like "I hope you're doing well", do not introduce yourself.
- Same length or shorter.
Return ONLY JSON: {"body": "..."}"""


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)
_OBJ = re.compile(r"\{.*\}", re.S)


def extract_body(content: str) -> Optional[str]:
    """Pull {"body": ...} out of a model reply that may wrap it in prose or code fences.

    Returns None when no JSON body is found, so the validated template draft is used.
    """
    text = _FENCE.sub("", content.strip())
    m = _OBJ.search(text)
    if not m:
        return None
    try:
        body = json.loads(m.group(0)).get("body", "")
    except (ValueError, AttributeError):
        return None
    return body.strip() if isinstance(body, str) and body.strip() else None


# NVIDIA's free tier rate-limits bursts (429). Cap concurrent calls; a compose that can't
# get a slot quickly keeps its validated template draft instead of stalling the tick.
_slots = threading.BoundedSemaphore(max(1, settings.llm_max_concurrency))
_ok_cache: dict[tuple, str] = {}


def _cached(draft: str, voice: str, taboos: tuple[str, ...]) -> Optional[str]:
    key = (draft, voice, taboos)
    if key in _ok_cache:
        return _ok_cache[key]
    if not _slots.acquire(timeout=0.5):
        return None
    try:
        body = _call(draft, voice, taboos)
    finally:
        _slots.release()
    if body and len(_ok_cache) < 4096:  # cache successes only, so a 429 is retried next time
        _ok_cache[key] = body
    return body


def _call(draft: str, voice: str, taboos: tuple[str, ...]) -> Optional[str]:
    prompt = f"CATEGORY VOICE: {voice}\nAVOID WORDS: {', '.join(taboos)}\n\nDRAFT:\n{draft}"
    try:
        payload = {"model": settings.llm_model, "temperature": 0, "max_tokens": 400,
                   "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]}
        if settings.llm_supports_json_mode:
            payload["response_format"] = {"type": "json_object"}
        if settings.llm_is_nvidia:
            # Nemotron models reason by default; a pure rephrase needs no thinking and
            # thinking pushes latency past the tick budget.
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        r = httpx.post(
            f"{settings.llm_base_url}/chat/completions",
            headers={"Authorization": f"Bearer {settings.llm_api_key}", "Accept": "application/json"},
            json=payload,
            timeout=settings.llm_timeout_s,
        )
        r.raise_for_status()
        content = r.json()["choices"][0]["message"]["content"] or ""
        return extract_body(content)
    except Exception as e:  # network, quota, parse — all fall back
        log.warning("llm polish failed: %s", e)
        return None


def polish(draft: str, voice: str, taboos: list[str]) -> tuple[str, str]:
    """Returns (body, source) where source is 'llm' or 'template:<reason>'."""
    if not settings.llm_active:
        return draft, "template"
    cand = _cached(draft, voice, tuple(taboos))
    if not cand:
        return draft, "template:llm_unavailable"
    ok, why = validate_rewrite(cand, draft, taboos)
    return (cand, "llm") if ok else (draft, f"template:rejected_{why}")
