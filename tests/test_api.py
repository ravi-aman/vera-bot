import copy

import pytest

from conftest import push

REQUIRED = {"conversation_id", "merchant_id", "customer_id", "send_as", "trigger_id", "template_name",
            "template_params", "body", "cta", "suppression_key", "rationale"}


def tick(client, ids, now="2026-04-26T10:30:00Z"):
    r = client.post("/v1/tick", json={"now": now, "available_triggers": ids})
    assert r.status_code == 200
    return r.json()["actions"]


def test_healthz_and_metadata(client):
    h = client.get("/v1/healthz").json()
    assert h["status"] == "ok" and h["contexts_loaded"] == {"category": 0, "merchant": 0, "customer": 0, "trigger": 0}
    md = client.get("/v1/metadata").json()
    assert {"team_name", "team_members", "model", "approach", "contact_email", "version", "submitted_at"} <= set(md)


def test_context_contract(client, seeds):
    m = seeds["M"]["m_001_drmeera_dentist_delhi"]
    r = push(client, "merchant", m["merchant_id"], m)
    assert r.status_code == 200 and r.json()["accepted"] is True and r.json()["ack_id"] and r.json()["stored_at"]
    r = push(client, "merchant", m["merchant_id"], m)            # same version
    assert r.status_code == 409 and r.json() == {"accepted": False, "reason": "stale_version", "current_version": 1}
    r = client.post("/v1/context", json={"scope": "bogus", "context_id": "x", "version": 1, "payload": {}})
    assert r.status_code == 400 and r.json()["reason"] == "invalid_scope"
    r = client.post("/v1/context", content=b"{not json")
    assert r.status_code == 400 and r.json()["accepted"] is False


def test_healthz_counts_full_dataset(client, expanded):
    for slug, c in expanded["cats"].items():
        push(client, "category", slug, c)
    for mid, m in expanded["M"].items():
        push(client, "merchant", mid, m)
    for cid, c in expanded["C"].items():
        push(client, "customer", cid, c)
    assert client.get("/v1/healthz").json()["contexts_loaded"] == {"category": 5, "merchant": 50, "customer": 200, "trigger": 0}


def test_tick_empty_and_unknown(client):
    assert tick(client, []) == []
    assert tick(client, ["does_not_exist"]) == []


def test_tick_schema_and_suppression(loaded):
    acts = tick(loaded, ["trg_001_research_digest_dentists"])
    assert len(acts) == 1 and REQUIRED <= set(acts[0])
    a = acts[0]
    assert a["send_as"] == "vera" and a["suppression_key"] == "research:dentists:2026-W17" and "http" not in a["body"]
    assert tick(loaded, ["trg_001_research_digest_dentists"]) == []     # duplicate suppression


def test_one_merchant_message_per_tick(loaded):
    acts = tick(loaded, ["trg_001_research_digest_dentists", "trg_002_compliance_dci_radiograph",
                         "trg_022_cde_webinar_dentists", "trg_023_competitor_opened_dentist"])
    vera = [a for a in acts if a["send_as"] == "vera" and a["merchant_id"] == "m_001_drmeera_dentist_delhi"]
    assert len(vera) == 1 and vera[0]["trigger_id"] == "trg_002_compliance_dci_radiograph"   # urgency 4 wins
    # the others were not suppressed — they can go out on a later tick
    assert len(tick(loaded, ["trg_001_research_digest_dentists"])) == 1


def test_customer_facing_with_and_without_customer(client, seeds):
    for slug, c in seeds["cats"].items():
        push(client, "category", slug, c)
    m = seeds["M"]["m_001_drmeera_dentist_delhi"]
    push(client, "merchant", m["merchant_id"], m)
    push(client, "trigger", "trg_003_recall_due_priya", seeds["T"]["trg_003_recall_due_priya"])
    a = tick(client, ["trg_003_recall_due_priya"])[0]                    # no customer context yet
    assert a["send_as"] == "vera" and a["customer_id"] is None and "Wed 5 Nov, 6pm" in a["body"]
    t2 = copy.deepcopy(seeds["T"]["trg_003_recall_due_priya"]); t2["suppression_key"] = "recall:new"
    push(client, "trigger", "trg_003_recall_due_priya", t2, version=2)
    push(client, "customer", "c_001_priya_for_m001", seeds["C"]["c_001_priya_for_m001"])
    a = tick(client, ["trg_003_recall_due_priya"])[0]
    assert a["send_as"] == "merchant_on_behalf" and a["customer_id"] == "c_001_priya_for_m001"
    assert "Priya" in a["body"] and "₹299" in a["body"] and a["cta"] == "multi_choice_slot"


def test_unconsented_customer_never_messaged(client, seeds):
    for slug, c in seeds["cats"].items():
        push(client, "category", slug, c)
    m = seeds["M"]["m_010_sunrisepharm_pharmacy_lucknow"]
    push(client, "merchant", m["merchant_id"], m)
    push(client, "customer", "c_015_anonymous_for_m010", seeds["C"]["c_015_anonymous_for_m010"])
    push(client, "trigger", "t_x", {"id": "t_x", "scope": "customer", "kind": "customer_lapsed_soft",
                                    "merchant_id": m["merchant_id"], "customer_id": "c_015_anonymous_for_m010",
                                    "payload": {}, "urgency": 3, "suppression_key": "x:1"})
    a = tick(client, ["t_x"])[0]
    assert a["send_as"] == "vera" and a["customer_id"] is None


def test_category_and_merchant_updates_are_used(loaded, seeds):
    cat = copy.deepcopy(seeds["cats"]["dentists"])
    cat["digest"].insert(0, {"id": "d_new_item", "kind": "research", "title": "Silver diamine fluoride arrests 81% of early caries",
                             "source": "IJDR Nov 2026", "trial_n": 640, "summary": "Pediatric cohort study across 4 cities."})
    assert push(loaded, "category", "dentists", cat, version=2).status_code == 200
    push(loaded, "trigger", "trg_new", {"id": "trg_new", "scope": "merchant", "kind": "research_digest",
                                        "merchant_id": "m_001_drmeera_dentist_delhi",
                                        "payload": {"top_item_id": "d_new_item"}, "urgency": 2, "suppression_key": "r:new"})
    body = tick(loaded, ["trg_new"])[0]["body"]
    assert "IJDR Nov 2026" in body and "81%" in body and "640" in body
    m = copy.deepcopy(seeds["M"]["m_002_bharat_dentist_mumbai"])
    m["performance"]["calls"] = 3
    push(loaded, "merchant", m["merchant_id"], m, version=2)
    push(loaded, "trigger", "trg_dip2", {**seeds["T"]["trg_004_perf_dip_bharat"], "id": "trg_dip2", "suppression_key": "dip:2"})
    body = tick(loaded, ["trg_dip2"])[0]["body"]
    assert "30-day total is 3 " in body


def test_expired_offer_never_mentioned(loaded):
    acts = tick(loaded, ["trg_023_competitor_opened_dentist"])
    assert "Deep Cleaning" not in acts[0]["body"] and "₹299" in acts[0]["body"]


def test_expiry_policy_strict(loaded, monkeypatch):
    from vera.config import settings
    monkeypatch.setattr(settings, "expiry_policy", "strict")
    assert tick(loaded, ["trg_010_ipl_match_delhi"], now="2026-12-09T10:00:00Z") == []
    assert len(tick(loaded, ["trg_010_ipl_match_delhi"], now="2026-04-26T10:00:00Z")) == 1


def test_opt_out_suppresses_future_ticks(loaded):
    a = tick(loaded, ["trg_001_research_digest_dentists"])[0]
    r = loaded.post("/v1/reply", json={"conversation_id": a["conversation_id"], "merchant_id": a["merchant_id"],
                                       "from_role": "merchant", "message": "Not interested. Stop messaging me.",
                                       "received_at": "x", "turn_number": 2}).json()
    assert r["action"] == "end"
    assert tick(loaded, ["trg_022_cde_webinar_dentists"]) == []


def test_tick_cap_and_teardown(client, expanded):
    for slug, c in expanded["cats"].items():
        push(client, "category", slug, c)
    for mid, m in expanded["M"].items():
        push(client, "merchant", mid, m)
    for cid, c in expanded["C"].items():
        push(client, "customer", cid, c)
    for tid, t in expanded["T"].items():
        push(client, "trigger", tid, t)
    acts = tick(client, list(expanded["T"]))
    assert 0 < len(acts) <= 20
    assert len({a["conversation_id"] for a in acts}) == len(acts)
    for a in acts:
        assert REQUIRED <= set(a) and a["body"].strip()
    assert client.post("/v1/teardown").json()["wiped"]
    assert client.get("/v1/healthz").json()["contexts_loaded"]["merchant"] == 0


def test_keepalive_only_starts_on_render(monkeypatch):
    import threading
    from vera import keepalive
    monkeypatch.setattr(keepalive, "_started", False)
    monkeypatch.delenv("RENDER_EXTERNAL_URL", raising=False)
    assert keepalive.start() is False
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://example.invalid")
    monkeypatch.setenv("KEEPALIVE", "false")
    assert keepalive.start() is False
    monkeypatch.setenv("KEEPALIVE", "true")
    stop = threading.Event(); stop.set()  # thread exits immediately
    assert keepalive.start(stop) is True
    assert keepalive.start(stop) is False  # once per process
