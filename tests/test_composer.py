import json
import re

import pytest

from bot import compose
from vera.validator import URL_RE, numbers, taboo_hits

# Numbers our templates may introduce themselves (effort/time framings, never data claims).
TEMPLATE_CONSTANTS = {"1", "2", "3", "4", "5", "7", "10", "15", "24", "1-page", "60"}


def allowed_numbers(*ctxs) -> set[str]:
    blob = json.dumps([c for c in ctxs if c], ensure_ascii=False)
    out = numbers(blob)
    for raw in re.findall(r"-?\d+\.\d+", blob):
        v = float(raw)
        for x in (v, v * 100, abs(v) * 100):
            out |= {str(round(x)), f"{x:.1f}", f"{x:.0f}"}
    for d in re.findall(r"\d{4}-(\d{2})-(\d{2})", blob):   # dates rendered as '12 Nov'
        out |= {str(int(d[0])), str(int(d[1]))}
    for t in re.findall(r"T(\d{2}):(\d{2})", blob):          # times rendered as '7:30pm'
        h = int(t[0]); out |= {str(h % 12 or 12), f"{h % 12 or 12}:{t[1]}".replace(":", "")}
    return out | {n for n in TEMPLATE_CONSTANTS if n.isdigit()}


def all_cases(expanded):
    for t in expanded["T"].values():
        m = expanded["M"][t["merchant_id"]]
        c = expanded["C"].get(t.get("customer_id")) if t.get("customer_id") else None
        yield expanded["cats"][m["category_slug"]], m, t, c


def test_all_100_triggers_compose_cleanly(expanded):
    for cat, m, t, c in all_cases(expanded):
        out = compose(cat, m, t, c)
        b = out["body"]
        assert b and len(b) < 900, t["id"]
        assert not URL_RE.search(b), (t["id"], b)
        assert not taboo_hits(b, cat["voice"].get("vocab_taboo", [])), (t["id"], b)
        assert not re.search(r"\b[a-z]+_[a-z]+\b", b), ("snake_case leaked", t["id"], b)
        assert out["send_as"] in ("vera", "merchant_on_behalf")
        assert out["cta"] in ("binary_yes_no", "open_ended", "multi_choice_slot", "binary_confirm_cancel", "none")
        assert b.lower().count("reply") <= 2, ("multiple CTAs", t["id"], b)
        assert out["suppression_key"] == t["suppression_key"]
        assert out["rationale"]


def test_no_ungrounded_numbers(expanded):
    """Anti-hallucination: every number in a body exists in the contexts (or a formatted form of one)."""
    for cat, m, t, c in all_cases(expanded):
        b = compose(cat, m, t, c)["body"]
        bad = numbers(b) - allowed_numbers(cat, m, t, c)
        assert not bad, (t["id"], bad, b)


def test_deterministic(expanded):
    for cat, m, t, c in list(all_cases(expanded))[:40]:
        assert compose(cat, m, t, c) == compose(cat, m, t, c)


def test_dentist_salutation_and_language(seeds):
    cat, m = seeds["cats"]["dentists"], seeds["M"]["m_001_drmeera_dentist_delhi"]
    out = compose(cat, m, seeds["T"]["trg_001_research_digest_dentists"])
    assert out["body"].startswith("Dr. Meera") and "JIDA Oct 2026" in out["body"] and "2,100" in out["body"]
    assert "kijiye" in out["body"]               # hi in languages -> code-mix CTA


def test_tamil_first_merchant_stays_english(seeds):
    out = compose(seeds["cats"]["gyms"], seeds["M"]["m_008_zenyoga_gym_chennai"], seeds["T"]["trg_024_perf_spike_zen"])
    assert "kijiye" not in out["body"] and "Reply YES" in out["body"]


def test_hindi_customer_gets_hindi_register(seeds):
    out = compose(seeds["cats"]["pharmacies"], seeds["M"]["m_009_apollo_pharmacy_jaipur"],
                  seeds["T"]["trg_019_chronic_refill_grandfather"], seeds["C"]["c_013_grandfather_for_m009"])
    b = out["body"]
    assert out["send_as"] == "merchant_on_behalf" and "metformin, atorvastatin, telmisartan" in b
    assert "khatam" in b and "CONFIRM" in b and "Senior Citizen 15% OFF" in b


def test_ipl_weekend_contrarian(seeds):
    out = compose(seeds["cats"]["restaurants"], seeds["M"]["m_005_pizzajunction_restaurant_delhi"], seeds["T"]["trg_010_ipl_match_delhi"])
    assert "skip a dine-in" in out["body"] and "12%" in out["body"] and "Buy 1 Pizza Get 1 Free" in out["body"]


def test_missing_payload_fields_do_not_crash():
    out = compose({}, {"merchant_id": "m_x", "identity": {}}, {"id": "t", "kind": "brand_new_kind", "payload": {}})
    assert out["body"] and out["send_as"] == "vera"


def test_llm_extract_body_tolerates_wrapping():
    from vera.llm import extract_body
    assert extract_body('{"body": "Hi there"}') == "Hi there"
    assert extract_body('```json\n{"body": "Fenced"}\n```') == "Fenced"
    assert extract_body('Sure! Here it is: {"body": "Prose wrapped"} hope it helps') == "Prose wrapped"
    assert extract_body("no json at all") is None
    assert extract_body('{"body": ""}') is None
    assert extract_body("{broken") is None
