"""Fact extraction + formatting helpers.

Every number or name that ends up in a message must come through one of these
helpers from the supplied contexts — never invented. Helpers return None when the
underlying data is absent so callers can drop the sentence instead of guessing.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Iterable, Optional

# --------------------------------------------------------------------------- basics


def g(d: Any, *path: str, default: Any = None) -> Any:
    """Safe nested get: g(m, 'identity', 'name')."""
    cur = d
    for p in path:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(p)
        if cur is None:
            return default
    return cur


def inr(n: Any) -> str:
    """Indian-grouped integer: 124000 -> 1,24,000."""
    try:
        v = int(round(float(n)))
    except (TypeError, ValueError):
        return str(n)
    s = str(abs(v))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    return ("-" if v < 0 else "") + s


def pct(x: Any, signed: bool = False, digits: int = 0) -> Optional[str]:
    """0.18 -> '18%'; signed=True -> '+18%'. Accepts fractions (|x|<=3) or whole percents."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if abs(v) <= 3:
        v *= 100
    fmt = f"{{:{'+' if signed else ''}.{digits}f}}%"
    out = fmt.format(v)
    return out.replace(".0%", "%") if digits else out


def ctr_pct(x: Any) -> Optional[str]:
    try:
        return f"{float(x) * 100:.1f}%"
    except (TypeError, ValueError):
        return None


def humanize(token: Any) -> str:
    """'delivery_late' -> 'delivery late'; '6_month_cleaning' -> '6-month cleaning'."""
    s = str(token or "").strip()
    s = re.sub(r"(\d+)_(month|week|day|year)", r"\1-\2", s)
    return s.replace("_", " ").strip()


def parse_dt(s: Any) -> Optional[datetime]:
    if not s or not isinstance(s, str):
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        try:
            return datetime.combine(date.fromisoformat(s[:10]), datetime.min.time())
        except ValueError:
            return None


def nice_date(s: Any) -> Optional[str]:
    """'2026-12-15' -> '15 Dec'."""
    dt = parse_dt(s)
    if not dt:
        return None
    return f"{dt.day} {dt.strftime('%b')}"


def nice_date_year(s: Any) -> Optional[str]:
    dt = parse_dt(s)
    if not dt:
        return None
    return f"{dt.day} {dt.strftime('%b %Y')}"


def weekday_name(s: Any) -> Optional[str]:
    dt = parse_dt(s)
    return dt.strftime("%A") if dt else None


def nice_time(s: Any) -> Optional[str]:
    dt = parse_dt(s)
    if not dt:
        return None
    h, m = dt.hour, dt.minute
    suffix = "am" if h < 12 else "pm"
    h12 = h % 12 or 12
    return f"{h12}:{m:02d}{suffix}" if m else f"{h12}{suffix}"


def months_between(a: Any, b: Any) -> Optional[int]:
    da, db = parse_dt(a), parse_dt(b)
    if not da or not db:
        return None
    return abs((db.year - da.year) * 12 + db.month - da.month)


_ABBREV = ("dr", "mr", "mrs", "ms", "st", "vs", "no", "p", "e.g", "i.e", "approx", "mfr", "co")


def first_sentence(text: Any, max_len: int = 220) -> str:
    t = str(text or "").strip()
    out = t
    for m in re.finditer(r"[.!?](\s+|$)", t):
        prev = re.search(r"(\S+)$", t[: m.start()])
        word = (prev.group(1) if prev else "").lower().rstrip(".")
        if word in _ABBREV or re.fullmatch(r"[a-z]", word or "-"):
            continue
        out = t[: m.start() + 1]
        break
    return out if len(out) <= max_len else out[: max_len - 1].rsplit(" ", 1)[0] + "…"


def join_human(items: Iterable[str], conj: str = "and") -> str:
    items = [i for i in items if i]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + f" {conj} " + items[-1]


# --------------------------------------------------------------------------- merchant

CATEGORY_NOUN = {
    "dentists": ("clinic", "patients", "dental clinic"),
    "salons": ("salon", "clients", "salon"),
    "restaurants": ("restaurant", "diners", "restaurant"),
    "gyms": ("studio", "members", "gym"),
    "pharmacies": ("pharmacy", "customers", "pharmacy"),
}


def cat_nouns(slug: str) -> tuple[str, str, str]:
    return CATEGORY_NOUN.get(slug, ("business", "customers", "business"))


def owner_first(merchant: dict) -> Optional[str]:
    n = g(merchant, "identity", "owner_first_name")
    return str(n).strip() if n else None


def salutation(merchant: dict, category_slug: str) -> str:
    """'Dr. Meera' for dentists, owner first name otherwise, else business name."""
    first = owner_first(merchant)
    name = g(merchant, "identity", "name") or "there"
    if category_slug == "dentists":
        if first:
            return first if first.lower().startswith("dr") else f"Dr. {first}"
        return name
    return first or name


def biz_name(merchant: dict) -> str:
    return g(merchant, "identity", "name") or "your business"


def short_biz(merchant: dict) -> str:
    """Drop generic suffixes: 'Studio11 Family Salon' stays; used for customer sign-offs."""
    return biz_name(merchant)


def locality(merchant: dict) -> Optional[str]:
    return g(merchant, "identity", "locality")


def city(merchant: dict) -> Optional[str]:
    return g(merchant, "identity", "city")


def uses_hinglish(merchant: dict) -> bool:
    """Light Hindi-English code-mix when Hindi is a listed language and not behind a
    regional language (ta/te/kn) — e.g. ['en','ta','hi'] stays English."""
    langs = [str(x).lower() for x in (g(merchant, "identity", "languages") or [])]
    if "hi" not in langs:
        return False
    hi_idx = langs.index("hi")
    regional = [i for i, l in enumerate(langs) if l in ("ta", "te", "kn", "ml")]
    return not regional or hi_idx < min(regional)


def active_offers(merchant: dict) -> list[dict]:
    return [o for o in (merchant.get("offers") or []) if str(o.get("status", "")).lower() == "active" and o.get("title")]


def expired_offers(merchant: dict) -> list[dict]:
    return [o for o in (merchant.get("offers") or []) if str(o.get("status", "")).lower() in ("expired", "paused")]


def best_active_offer(merchant: dict, keywords: Iterable[str] = ()) -> Optional[str]:
    offers = active_offers(merchant)
    if not offers:
        return None
    kws = [k.lower() for k in keywords if k]
    for o in offers:
        t = o["title"].lower()
        if any(k in t for k in kws):
            return o["title"]
    # prefer service+price ("@ ₹") over % discounts
    priced = [o for o in offers if "₹" in o["title"] or "@" in o["title"]]
    return (priced or offers)[0]["title"]


def catalog_offer(category: dict, keywords: Iterable[str] = (), audience: Optional[str] = None) -> Optional[str]:
    """Canonical service+price pattern from the category catalog (a suggestion, not the merchant's live offer)."""
    cat = category.get("offer_catalog") or []
    kws = [k.lower() for k in keywords if k]
    pool = [o for o in cat if not audience or o.get("audience") in (audience, "all")] or cat
    for o in pool:
        if kws and any(k in o.get("title", "").lower() for k in kws):
            return o["title"]
    priced = [o for o in pool if o.get("type") in ("service_at_price", "free_service", "free_trial")]
    return (priced or pool)[0]["title"] if (priced or pool) else None


def perf(merchant: dict, key: str) -> Any:
    return g(merchant, "performance", key)


def peer(category: dict, key: str) -> Any:
    return g(category, "peer_stats", key)


def ctr_gap(merchant: dict, category: dict) -> Optional[tuple[str, str, bool]]:
    """(merchant_ctr, peer_ctr, below?)"""
    m, p = perf(merchant, "ctr"), peer(category, "avg_ctr")
    if m is None or p is None:
        return None
    return ctr_pct(m), ctr_pct(p), float(m) < float(p)


def review_theme(merchant: dict, sentiment: Optional[str] = None, theme: Optional[str] = None) -> Optional[dict]:
    themes = merchant.get("review_themes") or []
    for t in themes:
        if theme and t.get("theme") != theme:
            continue
        if sentiment and t.get("sentiment") != sentiment:
            continue
        return t
    return None


def top_positive_theme(merchant: dict) -> Optional[dict]:
    pos = [t for t in (merchant.get("review_themes") or []) if t.get("sentiment") == "pos"]
    return max(pos, key=lambda t: t.get("occurrences_30d") or 0) if pos else None


def signal_value(merchant: dict, prefix: str) -> Optional[str]:
    """signals like 'stale_posts:22d' -> '22d'; bare 'unverified_gbp' -> ''."""
    for s in merchant.get("signals") or []:
        s = str(s)
        if s == prefix:
            return ""
        if s.startswith(prefix + ":"):
            return s.split(":", 1)[1]
    return None


def has_signal(merchant: dict, prefix: str) -> bool:
    return signal_value(merchant, prefix) is not None


def last_merchant_message(merchant: dict) -> Optional[str]:
    for turn in reversed(merchant.get("conversation_history") or []):
        if turn.get("from") == "merchant" and turn.get("body"):
            return turn["body"]
    return None


def last_vera_message(merchant: dict) -> Optional[dict]:
    for turn in reversed(merchant.get("conversation_history") or []):
        if turn.get("from") == "vera":
            return turn
    return None


# --------------------------------------------------------------------------- category


def digest_item(category: dict, item_id: Optional[str] = None, kinds: Iterable[str] = ()) -> Optional[dict]:
    items = category.get("digest") or []
    if item_id:
        for it in items:
            if it.get("id") == item_id:
                return it
    kinds = list(kinds)
    for k in kinds:  # preserve preference order
        for it in items:
            if it.get("kind") == k:
                return it
    return None


def digest_by_keyword(category: dict, words: Iterable[str]) -> Optional[dict]:
    words = [w.lower() for w in words if w]
    for it in category.get("digest") or []:
        blob = f"{it.get('id', '')} {it.get('title', '')} {it.get('summary', '')}".lower()
        if any(w in blob for w in words):
            return it
    return None


MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def _month_idx(tok: str) -> Optional[int]:
    tok = tok.strip().lower()[:3]
    return MONTHS.index(tok) if tok in MONTHS else None


def seasonal_beat_for(category: dict, when: Optional[datetime]) -> Optional[dict]:
    """Seasonal beat whose month_range covers `when` (e.g. 'Oct-Dec', 'Jan', 'Feb 14')."""
    if not when:
        return None
    m = when.month - 1
    for b in category.get("seasonal_beats") or []:
        rng = str(b.get("month_range", ""))
        parts = re.split(r"\s*-\s*", rng)
        a = _month_idx(parts[0]) if parts else None
        z = _month_idx(parts[1]) if len(parts) > 1 else a
        if a is None or z is None:
            continue
        inside = a <= m <= z if a <= z else (m >= a or m <= z)
        if inside:
            return b
    return None


def best_trend(category: dict, words: Iterable[str] = ()) -> Optional[dict]:
    trends = category.get("trend_signals") or []
    words = [w.lower() for w in words if w]
    if words:
        for t in trends:
            if any(w in str(t.get("query", "")).lower() for w in words):
                return t
    return max(trends, key=lambda t: t.get("delta_yoy") or 0) if trends else None


def taboo_list(category: dict) -> list[str]:
    v = category.get("voice") or {}
    return [str(x) for x in (v.get("vocab_taboo") or v.get("taboos") or [])]


# --------------------------------------------------------------------------- customer


def customer_first(customer: dict) -> Optional[str]:
    """'Aanya (parent: Sneha)' -> addressee is the parent 'Sneha'."""
    name = str(g(customer, "identity", "name") or "").strip()
    if not name or name.startswith("("):
        return None
    m = re.search(r"\(parent:\s*([^)]+)\)", name)
    if m:
        return m.group(1).strip()
    return name


def customer_child(customer: dict) -> Optional[str]:
    name = str(g(customer, "identity", "name") or "")
    m = re.match(r"\s*([^()]+?)\s*\(parent:", name)
    return m.group(1).strip() if m else None


def customer_lang(customer: Optional[dict]) -> str:
    """Returns one of: 'hinglish', 'hindi', 'english', plus regional mixes mapped to english."""
    if not customer:
        return "english"
    pref = str(g(customer, "identity", "language_pref") or "").lower()
    if pref in ("hi", "hindi"):
        return "hindi"
    if "hi" in pref and "mix" in pref:
        return "hinglish"
    return "english"


def regional_greeting(customer: Optional[dict]) -> Optional[str]:
    pref = str(g(customer, "identity", "language_pref") or "").lower()
    if pref.startswith("ta"):
        return "Vanakkam"
    if pref.startswith("te"):
        return "Namaskaram"
    if pref.startswith("kn"):
        return "Namaskara"
    return None


def consent_ok(customer: dict, trigger_kind: str = "") -> tuple[bool, str]:
    """Deterministic consent gate for customer-facing sends."""
    consent = customer.get("consent") or {}
    prefs = customer.get("preferences") or {}
    if not consent.get("opted_in_at"):
        return False, "they have no recorded opt-in for messages"
    scope = consent.get("scope") or []
    if not scope:
        return False, "they haven't consented to any message type"
    if prefs.get("reminder_opt_in") is False and trigger_kind in REMINDER_KINDS:
        return False, "they switched off reminders"
    if str(customer.get("state", "")).lower() == "churned" and "winback_offers" not in scope:
        return False, f"they are marked churned and only opted in to {', '.join(humanize(x) for x in scope)}"
    return True, f"consent scope {scope}"


REMINDER_KINDS = {
    "recall_due", "appointment_tomorrow", "chronic_refill_due", "trial_followup",
    "wedding_package_followup", "bridal_followup",
}


def slot_labels(trigger_payload: dict, limit: int = 2) -> list[str]:
    out = []
    for key in ("available_slots", "next_session_options", "slots"):
        for s in trigger_payload.get(key) or []:
            if isinstance(s, dict) and s.get("label"):
                out.append(s["label"])
            elif isinstance(s, str):
                out.append(s)
    return out[:limit]


def preferred_slot(customer: Optional[dict]) -> Optional[str]:
    p = g(customer, "preferences", "preferred_slots") if customer else None
    return humanize(p) if p else None
