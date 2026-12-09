"""Tick planner: which available triggers deserve a message right now.

Deterministic rules, in order:
  1. trigger must be stored; merchant must be stored (category may be partial)
  2. skip already-sent suppression keys, opted-out merchants/customers
  3. expiry: per EXPIRY_POLICY (strict -> drop expired; trust_judge -> judge's list is authoritative)
  4. rank by urgency (+ boosts for time-critical kinds), keep at most ONE merchant-facing
     message per merchant and ONE message per customer per tick (restraint > spam)
  5. compose in parallel under a hard time budget; anything late is dropped (not marked sent,
     so it can go out on a later tick)
"""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Any, Optional

from . import facts as F
from .composer import compose
from .config import settings
from .store import Store

log = logging.getLogger("vera.decision")

KIND_BOOST = {
    "supply_alert": 6, "regulation_change": 4, "active_planning_intent": 5, "chronic_refill_due": 3,
    "recall_due": 2, "appointment_tomorrow": 3, "ipl_match_today": 3, "renewal_due": 2, "perf_dip": 2,
    "review_theme_emerged": 1, "competitor_opened": 1,
}

_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="compose")


def _priority(trg: dict, order: int) -> tuple:
    try:
        urg = int(trg.get("urgency") or 1)
    except (TypeError, ValueError):
        urg = 1
    return (-(urg * 10 + KIND_BOOST.get(str(trg.get("kind")), 0)), order)


def _expired(trg: dict, now: Optional[str]) -> bool:
    exp, cur = F.parse_dt(trg.get("expires_at")), F.parse_dt(now)
    if not exp or not cur:
        return False
    if exp.tzinfo is None or cur.tzinfo is None:
        exp, cur = exp.replace(tzinfo=None), cur.replace(tzinfo=None)
    return cur > exp


def resolve(store: Store, tid: str) -> Optional[dict[str, Any]]:
    trg = store.get("trigger", tid)
    if not trg:
        return None
    pl = trg.get("payload") or {}
    mid = trg.get("merchant_id") or pl.get("merchant_id")
    merchant = store.get("merchant", mid)
    if not merchant:
        return None
    slug = merchant.get("category_slug") or pl.get("category") or ""
    category = store.get("category", slug) or {"slug": slug}
    cid = trg.get("customer_id") or pl.get("customer_id")
    customer = store.get("customer", cid) if cid else None
    return {"tid": tid, "trigger": trg, "merchant_id": mid, "merchant": merchant, "category": category,
            "customer_id": cid, "customer": customer}


def _conversation_id(store: Store, mid: str, tid: str, cid: Optional[str]) -> str:
    base = f"conv_{(cid or mid)}_{tid}"[:120]
    conv_id, n = base, 1
    while conv_id in store.conversations:
        n += 1
        conv_id = f"{base}_{n}"
    return conv_id


def plan_tick(store: Store, now: Optional[str], available: list[str]) -> list[dict[str, Any]]:
    t0 = time.monotonic()
    seen, cands = set(), []
    for order, tid in enumerate(available or []):
        if not isinstance(tid, str) or tid in seen:
            continue
        seen.add(tid)
        r = resolve(store, tid)
        if not r:
            continue
        trg = r["trigger"]
        sk = trg.get("suppression_key")
        if sk and sk in store.sent_suppression:
            continue
        if r["merchant_id"] in store.opted_out_merchants:
            continue
        if r["customer_id"] and r["customer_id"] in store.opted_out_customers:
            continue
        if settings.expiry_policy == "strict" and _expired(trg, now):
            continue
        # lane: customer-facing only if we actually hold the customer, else it becomes a merchant proxy
        customer_ok = bool(r["customer"]) and trg.get("scope") == "customer" and F.consent_ok(r["customer"], str(trg.get("kind", "")))[0]
        lane = ("customer", r["customer_id"]) if customer_ok else ("merchant", r["merchant_id"])
        cands.append((_priority(trg, order), lane, r))

    cands.sort(key=lambda x: x[0])
    chosen, used_lanes = [], set()
    for _, lane, r in cands:
        if lane in used_lanes:
            continue
        used_lanes.add(lane)
        chosen.append(r)
        if len(chosen) >= settings.max_actions_per_tick:
            break

    budget = max(1.0, settings.tick_budget_s - (time.monotonic() - t0))
    futs = {_pool.submit(compose, r["category"], r["merchant"], r["trigger"], r["customer"]): r for r in chosen}
    done, _ = wait(futs, timeout=budget)

    actions = []
    for fut, r in futs.items():  # dict order == priority order
        if fut not in done:
            log.warning("compose timed out for %s", r["tid"])
            continue
        try:
            out = fut.result()
        except Exception as e:  # pragma: no cover - compose already guards itself
            log.exception("compose crashed for %s: %s", r["tid"], e)
            continue
        if not out.get("body"):
            continue
        cust_id = out.get("customer_id")
        with store.lock:
            conv_id = _conversation_id(store, r["merchant_id"], r["tid"], cust_id)
            store.conversations[conv_id] = {
                "merchant_id": r["merchant_id"], "customer_id": cust_id, "trigger_id": r["tid"],
                "kind": out.get("trigger_kind"), "send_as": out["send_as"], "sent_bodies": [out["body"]],
                "turns": [{"from": "bot", "body": out["body"]}], "stage": "pitched", "auto_replies": 0,
                "hostile": 0, "ended": False, "action_steps": 0,
            }
            store.sent_suppression.add(out["suppression_key"])
            store.merchant_last_sent[r["merchant_id"]] = time.time()
        actions.append({
            "conversation_id": conv_id,
            "merchant_id": r["merchant_id"],
            "customer_id": cust_id,
            "send_as": out["send_as"],
            "trigger_id": r["tid"],
            "template_name": out["template_name"],
            "template_params": out["template_params"],
            "body": out["body"],
            "cta": out["cta"],
            "suppression_key": out["suppression_key"],
            "rationale": out["rationale"],
        })
    store.persist_runtime()
    return actions
