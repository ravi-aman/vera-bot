"""compose(category, merchant, trigger, customer=None) — framework-independent entry point.

Routing (deterministic):
  customer-scope trigger + valid CustomerContext + consent  -> customer strategy, send_as=merchant_on_behalf
  customer-scope trigger without usable customer/consent    -> merchant-facing proxy (ask merchant to approve)
  merchant-scope trigger                                    -> strategy by kind (generic fallback)
Then: optional LLM polish (validated) -> sanitize (URLs/jargon/taboos).
"""
from __future__ import annotations

import logging
from typing import Optional

from . import facts as F
from .llm import polish
from .strategies import (CUSTOMER_STRATEGIES, MERCHANT_STRATEGIES, Ctx, Draft, proxy_customer_trigger,
                         s_generic)
from .validator import sanitize

log = logging.getLogger("vera.composer")


def _route(ctx: Ctx) -> tuple[Draft, Optional[str], str]:
    """Returns (draft, customer_id_used, route_note)."""
    kind = ctx.kind
    is_customer_kind = ctx.trigger.get("scope") == "customer" or kind in CUSTOMER_STRATEGIES
    if is_customer_kind:
        cust = ctx.customer
        if cust and (not cust.get("merchant_id") or cust.get("merchant_id") == ctx.merchant.get("merchant_id")):
            ok, why = F.consent_ok(cust, kind)
            if ok:
                fn = CUSTOMER_STRATEGIES.get(kind)
                if fn is None:
                    from .strategies import c_followup as fn  # noqa: N813
                return fn(ctx), cust.get("customer_id"), why
            return (proxy_customer_trigger(Ctx(ctx.category, ctx.merchant, ctx.trigger, None), blocked_customer=cust,
                                           reason=why), None, f"consent gate: {why}")
        return proxy_customer_trigger(Ctx(ctx.category, ctx.merchant, ctx.trigger, None)), None, "no customer context"
    fn = MERCHANT_STRATEGIES.get(kind, s_generic)
    return fn(ctx), None, "merchant-scope"


def compose(category: dict, merchant: dict, trigger: dict, customer: Optional[dict] = None,
            use_llm: bool = True) -> dict:
    category = category or {}
    merchant = merchant or {}
    trigger = trigger or {}
    ctx = Ctx(category, merchant, trigger, customer)
    try:
        draft, cust_id, route = _route(ctx)
    except Exception as e:  # never let one bad payload crash a tick
        log.exception("strategy failed for %s: %s", ctx.kind, e)
        try:
            draft, cust_id, route = s_generic(ctx), None, f"fallback after error: {type(e).__name__}"
        except Exception:
            draft = Draft(body=f"{F.salutation(merchant, ctx.slug)}, quick update on your listing — "
                               "want me to share what changed this week? Reply YES.",
                          rationale="safe fallback")
            cust_id, route = None, "safe fallback"

    taboos = F.taboo_list(category)
    voice = str((category.get("voice") or {}).get("tone", ""))
    body, source = (polish(draft.body, voice, taboos) if use_llm else (draft.body, "template"))
    body = sanitize(body, taboos)

    send_as = draft.send_as if cust_id else "vera"
    kind = ctx.kind
    return {
        "body": body,
        "cta": draft.cta,
        "send_as": send_as,
        "suppression_key": trigger.get("suppression_key") or f"{kind}:{merchant.get('merchant_id')}:{trigger.get('id')}",
        "rationale": f"{draft.rationale} [route: {route}; composer: {source}]",
        "template_name": f"{'merchant' if send_as == 'merchant_on_behalf' else 'vera'}_{kind}_v1",
        "template_params": [sanitize(p, taboos) for p in draft.template_params if p is not None],
        "customer_id": cust_id,
        "trigger_kind": kind,
    }
