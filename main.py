"""Vera bot — FastAPI service for the magicpin AI Challenge.

Endpoints: GET /v1/healthz, GET /v1/metadata, POST /v1/context, POST /v1/tick,
POST /v1/reply, POST /v1/teardown (optional wipe).
Run: uvicorn main:app --host 0.0.0.0 --port 8080
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from vera.config import settings
from vera.conversation import ReplyEngine
from vera.decision import plan_tick
from vera.store import SCOPES, Store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("vera.api")

app = FastAPI(title="Vera merchant assistant", version=settings.bot_version)


@app.on_event("startup")
def _start_keepalive() -> None:
    from vera import keepalive
    if keepalive.start():
        log.info("keepalive pinger started")
store = Store(settings.sqlite_path)
engine = ReplyEngine(store)

MAX_CONTEXT_BYTES = 500 * 1024


def _bad(reason: str, details: str = "", status: int = 400) -> JSONResponse:
    return JSONResponse(status_code=status, content={"accepted": False, "reason": reason, "details": details})


async def _json(request: Request) -> Any:
    raw = await request.body()
    try:
        return json.loads(raw.decode("utf-8") or "null"), len(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        return e, len(raw)


# ----------------------------------------------------------------------- health / metadata


@app.get("/v1/healthz")
async def healthz() -> dict:
    return {"status": "ok", "uptime_seconds": int(time.time() - store.started), "contexts_loaded": store.counts()}


@app.get("/v1/metadata")
async def metadata() -> dict:
    return {
        "team_name": settings.team_name,
        "team_members": settings.team_members,
        "model": settings.llm_model if settings.llm_active else "deterministic-composer (no LLM key configured)",
        "approach": ("Deterministic 4-context composer with per-trigger-kind strategies (36 kind names + generic), "
                     "fact-grounded validation (no ungrounded numbers/URLs/taboos), consent + suppression gates, "
                     "optional temperature-0 LLM polish that is rejected if it adds facts; rule-based multi-turn "
                     "engine with auto-reply ladder, intent-to-action switch and opt-out handling."),
        "contact_email": settings.contact_email,
        "version": settings.bot_version,
        "submitted_at": settings.submitted_at,
    }


# ----------------------------------------------------------------------- context


@app.post("/v1/context")
async def push_context(request: Request):
    body, size = await _json(request)
    if isinstance(body, Exception) or not isinstance(body, dict):
        return _bad("malformed_json", "body must be a JSON object")
    if size > MAX_CONTEXT_BYTES:
        return _bad("payload_too_large", f"{size} bytes > 500KB")
    scope, cid, version, payload = body.get("scope"), body.get("context_id"), body.get("version"), body.get("payload")
    if scope not in SCOPES:
        return _bad("invalid_scope", f"scope must be one of {list(SCOPES)}")
    if not isinstance(cid, str) or not cid.strip():
        return _bad("invalid_context_id", "context_id must be a non-empty string")
    if isinstance(version, bool) or not isinstance(version, int) or version < 0:
        return _bad("invalid_version", "version must be a non-negative integer")
    if not isinstance(payload, dict):
        return _bad("invalid_payload", "payload must be a JSON object")
    accepted, current, stored_at = store.put(scope, cid, version, payload)
    if not accepted:
        return JSONResponse(status_code=409, content={"accepted": False, "reason": "stale_version", "current_version": current})
    return {"accepted": True, "ack_id": f"ack_{cid}_v{version}_{uuid.uuid4().hex[:6]}", "stored_at": stored_at}


# ----------------------------------------------------------------------- tick


@app.post("/v1/tick")
async def tick(request: Request):
    body, _ = await _json(request)
    if isinstance(body, Exception) or not isinstance(body, dict):
        return {"actions": []}
    available = body.get("available_triggers") or []
    if not isinstance(available, list):
        available = []
    try:
        actions = await asyncio.wait_for(
            asyncio.to_thread(plan_tick, store, body.get("now"), available),
            timeout=settings.tick_budget_s + 1.5)
    except asyncio.TimeoutError:
        log.error("tick exceeded budget; returning no actions")
        actions = []
    except Exception as e:  # never 500 on tick
        log.exception("tick failed: %s", e)
        actions = []
    return {"actions": actions[: settings.max_actions_per_tick]}


# ----------------------------------------------------------------------- reply


@app.post("/v1/reply")
async def reply(request: Request):
    body, _ = await _json(request)
    if isinstance(body, Exception) or not isinstance(body, dict) or not body.get("conversation_id"):
        return JSONResponse(status_code=400, content={"action": "end", "rationale": "malformed reply payload"})
    try:
        return await asyncio.wait_for(asyncio.to_thread(engine.respond, body), timeout=20)
    except Exception as e:
        log.exception("reply failed: %s", e)
        return {"action": "wait", "wait_seconds": 1800, "rationale": "Internal error while composing; backing off safely."}


# ----------------------------------------------------------------------- teardown


@app.post("/v1/teardown")
async def teardown():
    store.wipe()
    return {"status": "ok", "wiped": True}


@app.get("/")
async def root():
    return {"service": "vera-bot", "endpoints": ["/v1/healthz", "/v1/metadata", "/v1/context", "/v1/tick", "/v1/reply"]}
