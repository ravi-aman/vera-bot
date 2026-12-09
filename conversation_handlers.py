"""Optional multi-turn handler (challenge-brief §7.4).

    respond(state, merchant_message) -> {action: send|wait|end, body?, cta?, wait_seconds?, rationale}

`state` is a dict carrying the contexts and conversation so far:
    {"conversation_id", "category", "merchant", "trigger", "customer"?, "history"?: [{"from","body"}], "from_role"?}
The same ReplyEngine powers POST /v1/reply.
"""
from __future__ import annotations

from vera.conversation import ReplyEngine
from vera.store import Store


def respond(state: dict, merchant_message: str) -> dict:
    store = state.get("_store")
    if store is None:  # self-contained: seed a private store from the state's contexts
        store = Store()
        m = state.get("merchant") or {}
        c = state.get("category") or {}
        t = state.get("trigger") or {}
        cu = state.get("customer")
        if c.get("slug"):
            store.put("category", c["slug"], 1, c)
        if m.get("merchant_id"):
            store.put("merchant", m["merchant_id"], 1, m)
        if t.get("id"):
            store.put("trigger", t["id"], 1, t)
        if cu and cu.get("customer_id"):
            store.put("customer", cu["customer_id"], 1, cu)
        conv_id = state.get("conversation_id", "conv_local")
        hist = state.get("history") or []
        store.conversations[conv_id] = {
            "merchant_id": m.get("merchant_id"), "customer_id": (cu or {}).get("customer_id"),
            "trigger_id": t.get("id"), "kind": t.get("kind"), "send_as": "vera",
            "sent_bodies": [h["body"] for h in hist if h.get("from") in ("vera", "bot")],
            "turns": [{"from": "bot" if h.get("from") in ("vera", "bot") else h.get("from", "merchant"), "body": h.get("body", "")} for h in hist],
            "stage": "pitched", "auto_replies": 0, "hostile": 0, "ended": False, "action_steps": 0,
        }
        state["_store"] = store
    engine = ReplyEngine(store)
    m = state.get("merchant") or {}
    return engine.respond({"conversation_id": state.get("conversation_id", "conv_local"),
                           "merchant_id": m.get("merchant_id"), "customer_id": (state.get("customer") or {}).get("customer_id"),
                           "from_role": state.get("from_role", "merchant"), "message": merchant_message,
                           "turn_number": len(state.get("history") or []) + 2})
