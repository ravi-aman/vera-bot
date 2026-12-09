"""Deterministic output guards: URLs, taboo vocabulary, internal jargon, ungrounded
numbers, CTA shape. Used on every outbound body and to accept/reject LLM rewrites."""
from __future__ import annotations

import re
from typing import Iterable

URL_RE = re.compile(r"(https?://\S+|www\.\S+|(?<!\S)[a-z0-9-]{2,}\.(?:com|in|org|net|io)(?:/\S*)?(?!\w))", re.I)
NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
SNAKE_RE = re.compile(r"\b[a-z]+(?:_[a-z0-9]+)+\b")

# Never surface pipeline vocabulary to a merchant (simulator penalises "internal jargon").
JARGON = {
    "suppression_key", "suppression key", "trigger_id", "payload", "context_id",
    "merchant_on_behalf", "ctr_below_peer_median", "signal:", "customer_aggregate",
}

# Phrases the intent-transition check treats as "still qualifying".
QUALIFYING = ("would you", "do you", "can you tell", "what if", "how about")

# Hype that breaks clinical / pharmacy voice regardless of category taboos.
GLOBAL_TABOO = ("guaranteed", "100% safe", "miracle", "best in city", "amazing deal", "cure")


def strip_urls(text: str) -> str:
    return re.sub(r"\s{2,}", " ", URL_RE.sub("", text)).strip()


def humanize_snake(text: str) -> str:
    return SNAKE_RE.sub(lambda m: m.group(0).replace("_", " "), text)


def taboo_hits(text: str, taboos: Iterable[str]) -> list[str]:
    low = text.lower()
    hits = []
    for t in list(taboos) + list(GLOBAL_TABOO):
        core = re.sub(r"\s*\(.*?\)", "", str(t)).strip().lower()
        if core and re.search(r"\b" + re.escape(core) + r"\b", low):
            hits.append(core)
    return hits


def numbers(text: str) -> set[str]:
    return {n.replace(",", "").rstrip(".") for n in NUM_RE.findall(text)}


def ungrounded_numbers(candidate: str, allowed_text: str) -> set[str]:
    """Numbers in `candidate` that never appear in `allowed_text` (the trusted draft + facts)."""
    allowed = numbers(allowed_text)
    return {n for n in numbers(candidate) if n not in allowed}


def has_qualifying(text: str) -> bool:
    low = text.lower()
    return any(q in low for q in QUALIFYING)


def sanitize(body: str, taboos: Iterable[str] = ()) -> str:
    """Final pass on any outbound body. Removes URLs + snake_case leakage; taboo words
    are dropped from the sentence they appear in (only possible via quoted data)."""
    out = strip_urls(body)
    out = humanize_snake(out)
    for j in JARGON:
        out = re.sub(re.escape(j), "", out, flags=re.I)
    for hit in taboo_hits(out, taboos):
        out = re.sub(r"\b" + re.escape(hit) + r"\b", "", out, flags=re.I)
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r" +([,.!?])", r"\1", out)
    return out.strip()


def validate_rewrite(candidate: str, draft: str, taboos: Iterable[str]) -> tuple[bool, str]:
    """Accept an LLM rewrite only if it is at least as safe as the deterministic draft."""
    if not candidate or len(candidate) < 30:
        return False, "empty/short"
    if URL_RE.search(candidate):
        return False, "url"
    if taboo_hits(candidate, taboos):
        return False, "taboo"
    bad = ungrounded_numbers(candidate, draft)
    if bad:
        return False, f"ungrounded numbers {sorted(bad)}"
    if len(candidate) > max(int(len(draft) * 1.35), len(draft) + 120):
        return False, "too long"
    # CTA must survive and remain the last sentence
    tail = candidate.strip()[-160:].lower()
    if not any(k in tail for k in ("reply", "yes", "confirm", "?", "batao", "bataiye", "kijiye")):
        return False, "cta lost"
    if candidate.lower().count("reply ") > 2:
        return False, "multiple ctas"
    return True, "ok"
