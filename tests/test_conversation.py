import pytest

from vera.conversation import classify
from vera.validator import QUALIFYING


def reply(client, conv, msg, mid="m_001_drmeera_dentist_delhi", turn=2, role="merchant"):
    r = client.post("/v1/reply", json={"conversation_id": conv, "merchant_id": mid, "customer_id": None,
                                       "from_role": role, "message": msg, "received_at": "2026-04-26T10:45:00Z",
                                       "turn_number": turn})
    assert r.status_code == 200
    return r.json()


@pytest.mark.parametrize("msg,intent", [
    ("STOP", "opt_out"), ("Not interested. Stop messaging me.", "opt_out"), ("mat bhejo", "opt_out"),
    ("Thank you for contacting us! Our team will respond shortly.", "auto_reply"),
    ("Aapki jaankari ke liye bahut-bahut shukriya.", "auto_reply"),
    ("This is useless spam", "hostile"), ("Ok lets do it. Whats next?", "commit"), ("haan kar do", "commit"),
    ("ji nahi", "decline"), ("busy right now, later", "later"), ("can you help me file my GST?", "off_topic"),
    ("How much does it cost?", "question"), ("keratin", "neutral"),
])
def test_classify(msg, intent):
    assert classify(msg, []) == intent


def test_auto_reply_ladder_same_conversation(loaded):
    msg = "Thank you for contacting Dr. Meera's Dental Clinic! Our team will respond shortly."
    acts = [reply(loaded, "c_auto", msg, turn=t)["action"] for t in (2, 3, 4)]
    assert acts == ["send", "wait", "end"]


def test_auto_reply_ladder_across_conversations(loaded):
    msg = "Thank you for contacting us! Our team will respond shortly."
    acts = [reply(loaded, f"c_auto_{i}", msg)["action"] for i in range(1, 4)]
    assert acts == ["send", "wait", "end"]


def test_intent_transition_switches_to_action(loaded):
    r = reply(loaded, "c_intent", "Ok lets do it. Whats next?")
    body = r["body"].lower()
    assert r["action"] == "send" and not any(q in body for q in QUALIFYING)
    assert any(w in body for w in ["done", "sending", "draft", "confirm", "proceed", "next"])
    r2 = reply(loaded, "c_intent", "yes confirm", turn=3)
    assert r2["action"] == "send" and r2["body"] != r["body"]
    assert reply(loaded, "c_intent", "ok", turn=4)["action"] == "end"


def test_hostile_then_offtopic_then_abuse(loaded):
    r = reply(loaded, "c_h", "Why do you keep bothering me, this is useless")
    assert r["action"] == "send" and "Sorry" in r["body"] and "STOP" in r["body"]
    r = reply(loaded, "c_h", "can you also help me file my GST?", turn=3)
    assert r["action"] == "send" and "GST" in r["body"] and "CA" in r["body"]
    assert reply(loaded, "c_h", "bakwas", turn=4)["action"] == "end"


def test_stop_ends_and_stays_ended(loaded):
    assert reply(loaded, "c_s", "Stop messaging me. This is useless spam.")["action"] == "end"
    assert reply(loaded, "c_s", "hello?", turn=3)["action"] == "end"


def test_no_repeated_bodies_over_many_turns(loaded):
    bodies = []
    for t, msg in enumerate(["hmm", "hmm", "hmm", "hmm", "hmm"], start=2):
        r = reply(loaded, "c_rep", msg, turn=t)
        if r["action"] == "send":
            bodies.append(r["body"])
    assert len(bodies) == len(set(bodies))


def test_language_switch_per_turn(loaded):
    r = reply(loaded, "c_lang", "Kitna kharcha hoga iska?")
    assert r["action"] == "send" and "kijiye" in r["body"]


def test_question_answer_from_context(loaded):
    tick = loaded.post("/v1/tick", json={"now": "2026-04-26T10:30:00Z",
                                         "available_triggers": ["trg_001_research_digest_dentists"]}).json()["actions"][0]
    r = reply(loaded, tick["conversation_id"], "What's the source for this?")
    assert "JIDA Oct 2026, p.14" in r["body"]
    r = reply(loaded, tick["conversation_id"], "Yes please send the abstract", turn=3)
    assert r["action"] == "send" and "38%" in r["body"] and not any(q in r["body"].lower() for q in QUALIFYING)


def test_customer_slot_booking(loaded):
    loaded.post("/v1/context", json={"scope": "trigger", "context_id": "trg_003_recall_due_priya", "version": 1,
                                     "payload": {}})  # no-op (already stored)
    a = loaded.post("/v1/tick", json={"now": "x", "available_triggers": ["trg_003_recall_due_priya"]}).json()["actions"][0]
    assert a["send_as"] == "merchant_on_behalf"
    r = reply(loaded, a["conversation_id"], "1", role="customer")
    assert r["action"] == "send" and "Wed 5 Nov, 6pm" in r["body"]


def test_conversation_handlers_respond(seeds):
    from conversation_handlers import respond
    state = {"conversation_id": "x", "category": seeds["cats"]["salons"], "merchant": seeds["M"]["m_003_studio11_salon_hyderabad"],
             "trigger": seeds["T"]["trg_008_curious_ask_studio11"], "history": [{"from": "vera", "body": "q"}]}
    r = respond(state, "Keratin")
    assert r["action"] == "send" and "Keratin" in r["body"]
