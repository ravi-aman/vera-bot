"""Optional LLM polish layer (OpenAI-compatible /chat/completions, temperature 0).

The deterministic draft is always computed first and is the fallback. The LLM may
only *rephrase* it for naturalness: the validator rejects any rewrite that adds a
number not present in the draft, drops the CTA, adds a URL or taboo word, or grows
too long. Any error/timeout -> draft is used unchanged.
"""
from __future__ import annotations

import json
import logging
from functools import lru_cache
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


@lru_cache(maxsize=2048)
def _cached(draft: str, voice: str, taboos: tuple[str, ...]) -> Optional[str]:
    prompt = f"CATEGORY VOICE: {voice}\nAVOID WORDS: {', '.join(taboos)}\n\nDRAFT:\n{draft}"
    try:
        r = httpx.post(
            f"{settings.llm_base_url}/chat/completions",
            headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            json={"model": settings.llm_model, "temperature": 0, "max_tokens": 400,
                  "response_format": {"type": "json_object"},
                  "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]},
            timeout=settings.llm_timeout_s,
        )
        r.raise_for_status()
        content = r.json()["choices"][0]["message"]["content"]
        body = json.loads(content).get("body", "")
        return body.strip() or None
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
