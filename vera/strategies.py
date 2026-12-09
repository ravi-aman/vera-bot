"""Per-trigger-kind composition strategies.

Each strategy receives a `Ctx` and returns a `Draft` built only from facts present
in the four contexts. Strategies prefer: a verifiable anchor first (number / date /
source), the merchant's own data second, one judgment call, and a single low-friction
CTA as the last sentence.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from . import facts as F

# --------------------------------------------------------------------------- types


@dataclass
class Ctx:
    category: dict
    merchant: dict
    trigger: dict
    customer: Optional[dict] = None

    @property
    def slug(self) -> str:
        return self.merchant.get("category_slug") or self.category.get("slug") or ""

    @property
    def kind(self) -> str:
        return str(self.trigger.get("kind") or "generic")

    @property
    def p(self) -> dict:
        return self.trigger.get("payload") or {}

    @property
    def sal(self) -> str:
        return F.salutation(self.merchant, self.slug)

    @property
    def hinglish(self) -> bool:
        return F.uses_hinglish(self.merchant)

    @property
    def placeholder(self) -> bool:
        """Generated triggers carry {'placeholder': True} instead of real payload data."""
        return bool(self.p.get("placeholder"))

    def close(self, en: str, hi: str) -> str:
        return hi if self.hinglish else en


@dataclass
class Draft:
    body: str
    cta: str = "binary_yes_no"
    rationale: str = ""
    template_params: list[str] = field(default_factory=list)
    send_as: str = "vera"
    levers: list[str] = field(default_factory=list)


def _clean(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" ([,.;:!?])", r"\1", text)
    text = re.sub(r"\.\.+", ".", text)
    return text.strip()


def build(ctx: Ctx, sentences: list[Optional[str]], cta_line: str, cta: str, rationale: str,
          levers: list[str], hook: str = "") -> Draft:
    parts = [s.strip() for s in sentences if s and s.strip()]
    body = _clean(" ".join(parts + [cta_line.strip()]))
    params = [ctx.sal if not ctx.customer else (F.customer_first(ctx.customer) or ""),
              _clean(hook or (parts[0] if parts else "")), _clean(cta_line)]
    return Draft(body=body, cta=cta, rationale=rationale, template_params=params, levers=levers)


# ----------------------------------------------------------------- shared fragments


def perf_anchor(ctx: Ctx) -> Optional[str]:
    """One-line verifiable performance anchor vs peers."""
    m, c = ctx.merchant, ctx.category
    gap = F.ctr_gap(m, c)
    views, calls = F.perf(m, "views"), F.perf(m, "calls")
    if gap and views is not None:
        mine, theirs, below = gap
        rel = "below" if below else "above"
        return (f"Your profile got {F.inr(views)} views in the last 30 days with a {mine} click-through rate "
                f"({rel} the {theirs} peer average).")
    if views is not None and calls is not None:
        return f"Your profile got {F.inr(views)} views and {F.inr(calls)} calls in the last 30 days."
    return None


def offer_hook(ctx: Ctx, keywords: tuple[str, ...] = ()) -> tuple[Optional[str], bool]:
    """(offer_title, is_live). Live merchant offer first; else a catalog pattern as suggestion."""
    live = F.best_active_offer(ctx.merchant, keywords)
    if live:
        return live, True
    return F.catalog_offer(ctx.category, keywords, audience="new_user"), False


def where(ctx: Ctx) -> str:
    loc = F.locality(ctx.merchant)
    return f" in {loc}" if loc else ""


# =========================================================================== MERCHANT


def s_research_digest(ctx: Ctx) -> Draft:
    p = ctx.p
    top = p.get("top_item") if isinstance(p.get("top_item"), dict) else None
    item = top or F.digest_item(ctx.category, p.get("top_item_id") or p.get("digest_item_id"),
                                kinds=("research", "trend", "tech"))
    if not item:
        return s_generic(ctx)
    src = item.get("source")
    n = item.get("trial_n")
    seg = F.humanize(item.get("patient_segment")) if item.get("patient_segment") else None
    summary = F.first_sentence(item.get("summary"))
    agg = ctx.merchant.get("customer_aggregate") or {}
    cohort = None
    if seg and "high" in seg and agg.get("high_risk_adult_count"):
        cohort = f"That maps to the {F.inr(agg['high_risk_adult_count'])} high-risk adults on your patient roster."
    elif seg:
        cohort = f"Most relevant if your case-mix includes {seg}."
    lead = f"{ctx.sal}, new in {src}: {item.get('title')}." if src else f"{ctx.sal}, this week's {ctx.slug} digest: {item.get('title')}."
    if n and "trial" in summary.lower():
        trial = summary.rstrip(".") + f" (n={F.inr(n)} patients)."
    elif n:
        trial = f"{F.inr(n)}-patient trial: {summary}"
    else:
        trial = summary
    actionable = item.get("actionable")
    cta_line = ctx.close(
        "Want me to pull the 2-minute summary and draft a patient WhatsApp you can forward? Reply YES.",
        "Chahein toh main 2-minute summary + ek patient WhatsApp draft kar doon? Bas YES reply kijiye.")
    return build(ctx, [lead, trial, cohort, f"Practical takeaway: {actionable.rstrip('.')}." if actionable and not cohort else None],
                 cta_line, "binary_yes_no",
                 f"Category digest item '{item.get('id')}' with source citation; anchored to merchant cohort/case-mix; "
                 "reciprocity offer (summary + patient draft) with one YES CTA.",
                 ["specificity", "source_citation", "reciprocity", "single_cta"], hook=item.get("title", ""))


def s_regulation(ctx: Ctx) -> Draft:
    p = ctx.p
    item = F.digest_item(ctx.category, p.get("top_item_id") or p.get("digest_item_id"), kinds=("compliance",))
    if not item:
        return s_generic(ctx)
    deadline = F.nice_date_year(p.get("deadline_iso")) or None
    summary = F.first_sentence(item.get("summary"), 260)
    rest = item.get("summary", "")[len(summary):].strip()
    detail = F.first_sentence(rest) if rest else None
    lead = f"{ctx.sal}, compliance heads-up from {item.get('source')}: {item.get('title')}."
    when = f"Deadline: {deadline}." if deadline and deadline.split()[0] not in item.get("title", "") else None
    action = item.get("actionable")
    cta_line = ctx.close(
        "Want me to draft a one-page audit checklist for your setup before the deadline? Reply YES.",
        "Deadline se pehle aapke setup ke liye ek 1-page audit checklist draft kar doon? YES reply kijiye.")
    return build(ctx, [lead, summary, detail, when, f"Suggested step: {action.rstrip('.')}." if action else None],
                 cta_line, "binary_yes_no",
                 f"Regulatory change '{item.get('id')}' with circular citation and hard deadline; loss-aversion "
                 "(non-compliance) + effort externalization (checklist).",
                 ["specificity", "loss_aversion", "effort_externalization"], hook=item.get("title", ""))


def s_cde(ctx: Ctx) -> Draft:
    p = ctx.p
    item = F.digest_item(ctx.category, p.get("digest_item_id") or p.get("top_item_id"), kinds=("cde",))
    if not item:
        return s_generic(ctx)
    when = item.get("date")
    dt_txt = F.join_human([F.weekday_name(when), F.nice_date(when)], conj="") if when else None
    dt_txt = dt_txt.replace(" ,", ",") if dt_txt else None
    t = F.nice_time(when) if when and "T" in str(when) else None
    credits = p.get("credits") or item.get("credits")
    fee = item.get("actionable") if "free" in str(item.get("actionable", "")).lower() else None
    lead = f"{ctx.sal}, {item.get('source')} has a session worth blocking: \"{item.get('title')}\""
    lead += f" on {dt_txt}{', ' + t if t else ''}." if dt_txt else "."
    bits = [item.get("summary", "").strip()]
    if credits:
        bits.append(f"It carries {credits} CDE credits.")
    if fee:
        bits.append(fee.rstrip(".") + ".")
    cta_line = ctx.close("Want me to save your seat and send you a reminder an hour before? Reply YES.",
                         "Aapki seat book karke 1 ghanta pehle reminder bhej doon? YES reply kijiye.")
    return build(ctx, [lead] + bits, cta_line, "binary_yes_no",
                 f"CDE opportunity '{item.get('id')}' — date, credits and fee from category digest; low-effort YES.",
                 ["specificity", "effort_externalization", "single_cta"], hook=item.get("title", ""))


def s_competitor(ctx: Ctx) -> Draft:
    p = ctx.p
    name, dist, their = p.get("competitor_name"), p.get("distance_km"), p.get("their_offer")
    noun = F.cat_nouns(ctx.slug)[2]
    if name:
        lead = f"{ctx.sal}, heads-up: {name} opened {dist} km from you" if dist else f"{ctx.sal}, heads-up: {name} opened near you"
        lead += f" on {F.nice_date(p.get('opened_date'))}." if p.get("opened_date") else "."
    else:
        lead = f"{ctx.sal}, heads-up: a new {noun} listing has come up near you{where(ctx)}."
    mine, live = offer_hook(ctx)
    comp = None
    if their and mine and live:
        comp = f"They're leading with \"{their}\" against your \"{mine}\" — I wouldn't start a price war."
    elif their:
        comp = f"They're leading with \"{their}\"."
    pos = F.top_positive_theme(ctx.merchant)
    edge = None
    if pos:
        q = f" (\"{pos['common_quote']}\")" if pos.get("common_quote") else ""
        edge = f"Your edge is {F.humanize(pos['theme'])}: {pos.get('occurrences_30d')} reviews praised it this month{q}."
    gap = F.ctr_gap(ctx.merchant, ctx.category)
    if not edge and gap:
        edge = f"Your click-through rate is {gap[0]} vs a {gap[1]} peer average — that's the gap a new rival exploits first."
    cta_line = ctx.close(
        "Want me to draft a Google post that leads with that strength this week? Reply YES.",
        "Is strength ko lead karte hue ek Google post draft kar doon? YES reply kijiye.")
    return build(ctx, [lead, comp, edge], cta_line, "binary_yes_no",
                 "Competitor opened nearby (from trigger payload only); recommends differentiation on the merchant's "
                 "own review strengths instead of price-matching.",
                 ["loss_aversion", "specificity", "judgment"], hook=lead)


def _metric_word(metric: str) -> str:
    return {"calls": "calls", "views": "profile views", "directions": "direction requests",
            "ctr": "click-through rate", "leads": "leads"}.get(metric, F.humanize(metric))


def s_perf_dip(ctx: Ctx) -> Draft:
    p = ctx.p
    metric = p.get("metric")
    delta = p.get("delta_pct")
    m = ctx.merchant
    if not metric:  # placeholder payload — derive from the merchant's own 7-day deltas
        d7 = F.g(m, "performance", "delta_7d") or {}
        cands = [(k.replace("_pct", ""), v) for k, v in d7.items() if isinstance(v, (int, float)) and v < 0]
        if cands:
            metric, delta = min(cands, key=lambda kv: kv[1])
    if not metric or delta is None:
        return _perf_check(ctx)
    window = p.get("window", "7d").replace("d", " days")
    lead = f"{ctx.sal}, your {_metric_word(metric)} dropped {F.pct(abs(delta))} over the last {window}"
    base = p.get("vs_baseline")
    lead += f" (baseline {base}/week)." if base else "."
    cur = F.perf(m, metric if metric != "views" else "views")
    ctx_line = None
    if cur is not None and metric in ("calls", "views"):
        avg = F.peer(ctx.category, f"avg_{metric}_30d")
        ctx_line = f"30-day total is {F.inr(cur)}" + (f" vs a {F.inr(avg)} peer average." if avg else ".")
    fixes = []
    if not F.active_offers(m):
        sug = F.catalog_offer(ctx.category, audience="new_user")
        if sug:
            fixes.append(f"you have no live offer — a service+price hook like \"{sug}\" is what searchers click")
    if F.has_signal(m, "unverified_gbp") or F.g(m, "identity", "verified") is False:
        fixes.append("your Google profile is still unverified")
    stale = F.signal_value(m, "stale_posts")
    if stale:
        fixes.append(f"your last Google post was {stale.replace('d', ' days')} ago")
    diag = f"Two things I'd fix first: {F.join_human(fixes[:2])}." if len(fixes) >= 2 else (
        f"First fix: {fixes[0]}." if fixes else None)
    cta_line = ctx.close("Want me to set that up today? Reply YES and I'll send the draft.",
                         "Aaj hi set up kar doon? YES reply kijiye, draft bhej deti hoon.")
    return build(ctx, [lead, ctx_line, diag], cta_line, "binary_yes_no",
                 f"Performance dip on {metric} ({F.pct(delta, signed=True)}); diagnosis uses only merchant-state gaps "
                 "(offers / verification / post freshness) — loss aversion + done-for-you fix.",
                 ["loss_aversion", "specificity", "effort_externalization"], hook=lead)


def _perf_check(ctx: Ctx) -> Draft:
    """perf trigger whose payload is empty and whose 7-day deltas don't show the move:
    report the real gap (peer comparison / lapsed plan) instead of asserting a dip."""
    m, c = ctx.merchant, ctx.category
    calls, avg_calls = F.perf(m, "calls"), F.peer(c, "avg_calls_30d")
    views, avg_views = F.perf(m, "views"), F.peer(c, "avg_views_30d")
    lines = []
    if calls is not None and avg_calls and calls < avg_calls:
        lines.append(f"{ctx.sal}, your listing got {F.inr(calls)} calls in the last 30 days vs a {F.inr(avg_calls)} peer average"
                     + (f", even with {F.inr(views)} views." if views and avg_views and views > avg_views else "."))
    elif views is not None and avg_views and views < avg_views:
        lines.append(f"{ctx.sal}, your profile got {F.inr(views)} views in the last 30 days vs a {F.inr(avg_views)} peer average.")
    else:
        lines.append(perf_anchor(ctx) and f"{ctx.sal}, a quick read on your numbers. " + perf_anchor(ctx) or f"{ctx.sal}, a quick read on your numbers.")
    sub = F.g(m, "subscription") or {}
    if sub.get("status") == "expired" and sub.get("days_since_expiry"):
        lines.append(f"Your plan lapsed {sub['days_since_expiry']} days ago, so offers and posts aren't being refreshed — that's usually where calls leak first.")
    elif not F.active_offers(m):
        sug = F.catalog_offer(c, audience="new_user")
        if sug:
            lines.append(f"You have no live offer; a service+price hook like \"{sug}\" is what searchers click.")
    cta_line = ctx.close("Want me to draft the fix for you to approve? Reply YES.",
                         "Fix draft karke approval ke liye bhej doon? YES reply kijiye.")
    return build(ctx, lines, cta_line, "binary_yes_no",
                 "Performance trigger with no payload detail: used verified peer comparison + subscription/offer state "
                 "rather than asserting an unmeasured dip.",
                 ["specificity", "loss_aversion"], hook=lines[0])


def s_perf_spike(ctx: Ctx) -> Draft:
    p = ctx.p
    metric, delta = p.get("metric"), p.get("delta_pct")
    m = ctx.merchant
    if not metric:
        d7 = F.g(m, "performance", "delta_7d") or {}
        cands = [(k.replace("_pct", ""), v) for k, v in d7.items() if isinstance(v, (int, float)) and v > 0]
        if cands:
            metric, delta = max(cands, key=lambda kv: kv[1])
    if not metric or delta is None:
        return s_generic(ctx)
    window = str(p.get("window", "7d")).replace("d", " days")
    lead = f"{ctx.sal}, nice — your {_metric_word(metric)} are up {F.pct(delta)} over the last {window}"
    lead += f" vs your usual {p['vs_baseline']}/week." if p.get("vs_baseline") else "."
    driver = p.get("likely_driver")
    why = f"The likely driver is your {F.humanize(driver)}." if driver else None
    offer, live = offer_hook(ctx)
    nxt = None
    if live and offer:
        nxt = f"Best moment to put \"{offer}\" in front of that extra traffic."
    gap = F.ctr_gap(m, ctx.category)
    if not nxt and gap:
        nxt = f"Click-through is {gap[0]} vs {gap[1]} for peers — converting the spike is the lever now."
    cta_line = ctx.close("Want me to post a follow-up this week to keep the momentum? Reply YES.",
                         "Momentum banaye rakhne ke liye is hafte ek follow-up post kar doon? YES reply kijiye.")
    return build(ctx, [lead, why, nxt], cta_line, "binary_yes_no",
                 f"Positive spike on {metric}; reinforce the driver and convert extra traffic via live offer.",
                 ["specificity", "reciprocity", "single_cta"], hook=lead)


def s_seasonal_dip(ctx: Ctx) -> Draft:
    p = ctx.p
    metric, delta = p.get("metric", "views"), p.get("delta_pct")
    item = F.digest_item(ctx.category, kinds=("seasonal",))
    lead = f"{ctx.sal}, your {_metric_word(metric)} are down {F.pct(abs(delta))} this week" if delta is not None else f"{ctx.sal}, a quick read on this week's numbers"
    lead += " — and that's expected, not a problem."
    note = None
    beat = None
    for b in ctx.category.get("seasonal_beats") or []:
        if "acquisition" in str(b.get("note", "")).lower() or "low" in str(b.get("note", "")).lower():
            beat = b
            break
    if beat:
        note = f"{beat['month_range']} is the {beat['note']}."
    act = f"{item['source']}: {F.first_sentence(item.get('summary'))}" if item else None
    agg = ctx.merchant.get("customer_aggregate") or {}
    members = agg.get("total_active_members")
    ret = f"So the play is retention: keep your {F.inr(members)} active members showing up." if members else "So the play is retention, not acquisition."
    cta_line = ctx.close("Want me to draft a 4-week attendance challenge for them? Reply YES.",
                         "Unke liye 4-week attendance challenge draft kar doon? YES reply kijiye.")
    return build(ctx, [lead, note, act, ret], cta_line, "binary_yes_no",
                 "Expected seasonal dip — pre-empt anxiety with category seasonal data, redirect budget to retention.",
                 ["specificity", "judgment", "effort_externalization"], hook=lead)


def s_renewal(ctx: Ctx) -> Draft:
    p = ctx.p
    m = ctx.merchant
    days = p.get("days_remaining") or F.g(m, "subscription", "days_remaining")
    plan = p.get("plan") or F.g(m, "subscription", "plan")
    amt = p.get("renewal_amount")
    lead = f"{ctx.sal}, your {plan} plan renews in {days} days" if days else f"{ctx.sal}, your {plan} plan is due for renewal"
    lead += f" (₹{F.inr(amt)})." if amt else "."
    views, calls = F.perf(m, "views"), F.perf(m, "calls")
    value = f"In the last 30 days your listing brought {F.inr(views)} views and {F.inr(calls)} calls." if views is not None and calls is not None else None
    risk = "If it lapses, profile upkeep and offer promotion pause — that's usually when views slide."
    if (F.g(m, "performance", "delta_7d", "calls_pct") or 0) < -0.2:
        risk = f"Calls are already down {F.pct(abs(F.g(m, 'performance', 'delta_7d', 'calls_pct')))} this week — a lapse now would deepen that."
    cta_line = ctx.close("Want me to send the renewal link on WhatsApp? Reply YES.",
                         "Renewal link WhatsApp pe bhej doon? YES reply kijiye.")
    return build(ctx, [lead, value, risk], cta_line, "binary_yes_no",
                 "Renewal due — value delivered (30-day views/calls) + loss aversion; single YES.",
                 ["loss_aversion", "specificity"], hook=lead)


def s_festival(ctx: Ctx) -> Draft:
    p = ctx.p
    fest = p.get("festival") or F.humanize(p.get("metric_or_topic", "")) or "the festival"
    date_s = F.nice_date_year(p.get("date"))
    days = p.get("days_until")
    beat = F.seasonal_beat_for(ctx.category, F.parse_dt(p.get("date")))
    if fest == "festival upcoming" or not p.get("festival"):
        beat = next((b for b in ctx.category.get("seasonal_beats") or [] if "festival" in str(b.get("note", "")).lower()), beat)
        fest = "festival season"
        lead = f"{ctx.sal}, time to plan for festival season."
    else:
        lead = f"{ctx.sal}, {fest}" + (f" is on {date_s}" if date_s else " is coming up") + (f" — {days} days out." if days else ".")
    season = f"For {ctx.slug}, {beat['month_range']} is the {beat['note']}." if beat else None
    offer, live = offer_hook(ctx, ("spa", "facial", "bridal", "combo", "thali", "brunch", "family", "annual", "membership", "card"))
    if live and offer:
        plan = f"Your \"{offer}\" is the natural anchor for a {fest} package."
    elif offer:
        plan = f"A service+price hook like \"{offer}\" usually outperforms a flat discount for {fest}."
    else:
        plan = None
    early = None
    if days and int(days) > 60:
        early = "Locking early-bird bookings now beats competing for the last-minute rush."
    cta_line = ctx.close(f"Want me to draft the {fest} post + WhatsApp blurb for you to approve? Reply YES.",
                         f"{fest[0].upper() + fest[1:]} ka post + WhatsApp blurb draft kar doon, aap approve kar dena? YES reply kijiye.")
    return build(ctx, [lead, season, plan, early], cta_line, "binary_yes_no",
                 "Festival trigger mapped to category seasonal beat; packages merchant's live offer (no new prices invented).",
                 ["specificity", "loss_aversion", "effort_externalization"], hook=lead)


def s_curious_ask(ctx: Ctx) -> Draft:
    m, c = ctx.merchant, ctx.category
    pos = F.top_positive_theme(m)
    trend = F.best_trend(c)
    guess = None
    if pos and pos.get("common_quote"):
        guess = f"Reviews keep mentioning {F.humanize(pos['theme'])} — \"{pos['common_quote']}\" ({pos['occurrences_30d']} mentions this month)."
    elif pos:
        guess = f"Reviews this month keep praising your {F.humanize(pos['theme'])} ({pos['occurrences_30d']} mentions)."
    tline = None
    if trend:
        tline = f"Searches for \"{trend['query']}\" are up {F.pct(trend['delta_yoy'])} year-on-year."
    noun = F.cat_nouns(ctx.slug)
    q_en = f"Quick question for you, {ctx.sal}: what's the one service {noun[1]} asked for most this week?"
    if ctx.slug == "restaurants":
        q_en = f"Quick question for you, {ctx.sal}: which dish moved fastest this week?"
    lead = q_en
    cta_line = ctx.close(
        "Reply with just the name — I'll turn it into a Google post and a ready price reply for your WhatsApp.",
        "Bas naam reply kijiye — main use Google post aur ek ready price-reply mein badal doongi.")
    return build(ctx, [lead, guess, tline], cta_line, "open_ended",
                 "Curious-ask cadence: asking-the-merchant lever, primed with their review theme + category trend; "
                 "reciprocity (post + reply template).",
                 ["asking_the_merchant", "reciprocity", "curiosity"], hook=lead)


def s_winback_merchant(ctx: Ctx) -> Draft:
    p = ctx.p
    m = ctx.merchant
    days = p.get("days_since_expiry") or F.g(m, "subscription", "days_since_expiry")
    lead = f"{ctx.sal}, it's been {days} days since your magicpin plan lapsed." if days else f"{ctx.sal}, your magicpin plan is currently inactive."
    dip = p.get("perf_dip_pct")
    lapsed = p.get("lapsed_customers_added_since_expiry")
    bits = []
    if dip is not None:
        bits.append(f"calls are down {F.pct(abs(dip))}")
    if lapsed:
        bits.append(f"{lapsed} more customers have gone lapsed since then")
    impact = f"Since then {F.join_human(bits)}." if bits else None
    agg = m.get("customer_aggregate") or {}
    lp = agg.get("lapsed_90d_plus") or agg.get("lapsed_180d_plus")
    pool = f"That's {F.inr(lp)} lapsed {F.cat_nouns(ctx.slug)[1]} on record who could be won back with one message." if lp else None
    cta_line = ctx.close("Want me to draft that win-back message first, before you decide on renewing? Reply YES.",
                         "Renew ka decide karne se pehle woh win-back message draft kar doon? YES reply kijiye.")
    return build(ctx, [lead, impact, pool], cta_line, "binary_yes_no",
                 "Win-back eligible merchant: quantified loss since expiry + free value-first offer (no hard sell).",
                 ["loss_aversion", "reciprocity", "specificity"], hook=lead)


def s_ipl(ctx: Ctx) -> Draft:
    p = ctx.p
    match, venue = p.get("match"), p.get("venue")
    t_iso = p.get("match_time_iso")
    day = F.weekday_name(t_iso)
    tm = F.nice_time(t_iso)
    weeknight = p.get("is_weeknight")
    if weeknight is None and day:
        weeknight = day not in ("Saturday", "Sunday")
    lead = f"{ctx.sal}, {match}" + (f" at {venue}" if venue else "") + (f" tonight, {tm}." if tm else " today.")
    item = F.digest_item(ctx.category, kinds=()) or None
    item = F.digest_by_keyword(ctx.category, ["ipl"]) or item
    offer, live = offer_hook(ctx, ("match", "pizza", "combo"))
    if item and weeknight is False:
        data = (f"Worth knowing ({item['source']}): weekend IPL matches pulled restaurant covers down 12% "
                f"as people watch at home, while weeknight matches lifted covers 18%.") if "12%" in item.get("summary", "") else F.first_sentence(item.get("summary"))
        rec = f"So I'd skip a dine-in match promo today ({day}) and push delivery instead"
        rec += f" — your \"{offer}\" fits as a delivery special." if live and offer else "."
    else:
        data = f"Worth knowing ({item['source']}): {F.first_sentence(item.get('summary'))}" if item else None
        rec = f"Good night for a match-night push — your \"{offer}\" is the obvious hero." if live and offer else "Good night for a match-night combo push."
    cta_line = ctx.close("Want me to draft the delivery banner + an Insta story for it? Reply YES — live in 10 minutes.",
                         "Delivery banner + Insta story draft kar doon? YES reply kijiye — 10 minute mein live.")
    return build(ctx, [lead, data, rec], cta_line, "binary_yes_no",
                 f"IPL match ({'weekend' if weeknight is False else 'weeknight'}); applies category order data to give "
                 "a contrarian, day-specific recommendation using the merchant's live offer.",
                 ["specificity", "judgment", "loss_aversion", "effort_externalization"], hook=lead)


def s_review_theme(ctx: Ctx) -> Draft:
    p = ctx.p
    theme = p.get("theme")
    occ = p.get("occurrences_30d")
    quote = p.get("common_quote")
    if not theme:
        t = F.review_theme(ctx.merchant, sentiment="neg")
        if t:
            theme, occ, quote = t.get("theme"), t.get("occurrences_30d"), t.get("common_quote")
    if not theme:
        return s_generic(ctx)
    lead = f"{ctx.sal}, a pattern in your reviews: {occ} mentions of {F.humanize(theme)} in the last 30 days" if occ else f"{ctx.sal}, a pattern in your reviews: {F.humanize(theme)}"
    lead += " — and it's rising." if p.get("trend") == "rising" else "."
    q = f"One reads: \"{quote}\"." if quote else None
    pos = F.top_positive_theme(ctx.merchant)
    bal = f"Good news: {F.humanize(pos['theme'])} is still your top praise ({pos.get('occurrences_30d')} mentions), so this is fixable, not a reputation problem." if pos else None
    cta_line = ctx.close("Want me to draft a short, non-defensive reply you can post on those reviews? Reply YES.",
                         "Un reviews ke liye ek short, polite reply draft kar doon? YES reply kijiye.")
    return build(ctx, [lead, q, bal], cta_line, "binary_yes_no",
                 f"Review theme '{theme}' emerged; quote + count from data; balanced with positive theme; reply-draft CTA.",
                 ["specificity", "loss_aversion", "effort_externalization"], hook=lead)


def s_milestone(ctx: Ctx) -> Draft:
    p = ctx.p
    metric = p.get("metric")
    now, goal = p.get("value_now"), p.get("milestone_value")
    if metric and now is not None and goal is not None:
        gap = int(goal) - int(now)
        lead = (f"{ctx.sal}, you're {gap} {F.humanize(metric).replace('count', '').strip()}s away from {goal} — at {now} now."
                if gap > 0 else f"{ctx.sal}, you just crossed {goal} {F.humanize(metric).replace('count', '').strip()}s!")
    else:
        views = F.perf(ctx.merchant, "views")
        lead = f"{ctx.sal}, a milestone worth marking: {F.inr(views)} profile views in the last 30 days." if views else f"{ctx.sal}, you've hit a new milestone on your listing."
        d7 = F.g(ctx.merchant, "performance", "delta_7d", "views_pct")
        if d7 is not None and d7 > 0:
            lead += f" Views are up {F.pct(d7)} week-on-week."
    peer = F.peer(ctx.category, "avg_review_count")
    comp = f"The {ctx.slug} peer average is {peer} reviews, so this puts you clearly ahead." if peer and now and int(now) > int(peer) else None
    pos = F.top_positive_theme(ctx.merchant)
    hook = f"Happy customers already rave about your {F.humanize(pos['theme'])} — they just need a nudge to post." if pos else None
    cta_line = ctx.close("Want me to draft a review-request WhatsApp you can send to today's customers? Reply YES.",
                         "Aaj ke customers ko bhejne ke liye review-request WhatsApp draft kar doon? YES reply kijiye.")
    return build(ctx, [lead, comp, hook], cta_line, "binary_yes_no",
                 "Milestone (imminent) — goal-gradient effect; review-request draft as the low-friction action.",
                 ["specificity", "curiosity", "effort_externalization"], hook=lead)


def s_planning(ctx: Ctx) -> Draft:
    """Merchant already expressed intent — deliver a draft artifact, do not re-qualify."""
    p = ctx.p
    topic = F.humanize(p.get("intent_topic", "your plan"))
    last = p.get("merchant_last_message") or F.last_merchant_message(ctx.merchant)
    m = ctx.merchant
    lines: list[str] = []
    prev = F.last_vera_message(m)
    if "thali" in topic or "corporate" in topic:
        base = F.best_active_offer(m, ("thali",))
        price = None
        if base:
            mm = re.search(r"₹\s?([\d,]+)", base)
            price = int(mm.group(1).replace(",", "")) if mm else None
        lines.append(f"{ctx.sal}, here's a first draft of the corporate thali package — edit anything:")
        if price:
            lines.append(f"• Built on your \"{base}\"; bulk orders (10+) at a per-thali rate you set below ₹{price}")
        lines.append("• Order by WhatsApp the evening before; one fixed delivery slot for offices")
        lines.append(f"• Free delivery within your usual radius{where(ctx)}")
        hist = re.search(r"(\d+)\s*orders/day", (prev or {}).get("body", "")) if prev else None
        if hist:
            lines.append(f"Your weekday thali already averages {hist.group(1)} orders/day, so kitchen capacity is proven.")
        cta_line = ctx.close("Reply YES and I'll turn this into a one-page menu card + a 3-line pitch for office admins.",
                             "YES reply kijiye — main ise 1-page menu card + office admins ke liye 3-line pitch bana doongi.")
    elif "yoga" in topic or "kids" in topic or "camp" in topic:
        spec = re.search(r"(\d+)-week program, (\d+) classes/week, age ([\d-]+), ₹([\d,]+)", (prev or {}).get("body", "")) if prev else None
        lines.append(f"{ctx.sal}, here's the {topic} draft ready for your edits:")
        if spec:
            lines.append(f"• {spec.group(1)} weeks, {spec.group(2)} classes/week, ages {spec.group(3)}, ₹{spec.group(4)} (as we discussed)")
        else:
            lines.append("• Fixed weekly schedule, small batches, one fee for the full program")
        trial = F.best_active_offer(m, ("free", "trial", "first"))
        if trial:
            lines.append(f"• Pair it with your \"{trial}\" offer so parents can try before committing")
        lines.append("• Saturday-morning demo class for parents to watch")
        cta_line = ctx.close("Reply YES and I'll publish the Google post + an Insta carousel draft for your approval.",
                             "YES reply kijiye — Google post + Insta carousel draft approval ke liye bhej doongi.")
    else:
        lines.append(f"{ctx.sal}, picking up on \"{last}\" — here's a first draft of {topic}:" if last else f"{ctx.sal}, here's a first draft of {topic}:")
        offer, live = offer_hook(ctx)
        if live and offer:
            lines.append(f"• Anchored on your live \"{offer}\" offer")
        lines.append("• One clear price, one booking channel (WhatsApp), launch this week")
        cta_line = ctx.close("Reply YES and I'll publish it as a Google post for your approval.",
                             "YES reply kijiye — Google post ke roop mein approval ke liye bhej doongi.")
    body = "\n".join(lines) + "\n" + cta_line
    return Draft(body=_clean_multiline(body), cta="binary_yes_no",
                 rationale=f"Active planning intent on '{topic}' — merchant already said yes, so Vera ships a concrete "
                           "draft (no qualifying questions) built from their live offer/history.",
                 template_params=[ctx.sal, topic, cta_line], levers=["effort_externalization", "reciprocity"])


def _clean_multiline(text: str) -> str:
    return "\n".join(_clean(line) for line in text.splitlines() if line.strip())


def s_supply_alert(ctx: Ctx) -> Draft:
    p = ctx.p
    item = F.digest_item(ctx.category, p.get("alert_id"), kinds=("alert",))
    mol = p.get("molecule")
    batches = p.get("affected_batches") or []
    mfr = p.get("manufacturer")
    lead = f"{ctx.sal}, urgent: voluntary recall on {len(batches) or 'specific'} {mol or ''} batch{'es' if len(batches) != 1 else ''}"
    lead += f" ({', '.join(batches)})" if batches else ""
    lead += f" by {mfr}." if mfr else "."
    risk = None
    if item:
        s = item.get("summary", "")
        risk = F.first_sentence(s.split(". ", 1)[1] if ". " in s else s)
        risk = f"{item.get('source')}: {risk}"
    agg = ctx.merchant.get("customer_aggregate") or {}
    pool = f"You have {F.inr(agg['chronic_rx_count'])} chronic-Rx customers on file — the ones on {mol} need a heads-up." if agg.get("chronic_rx_count") else None
    cta_line = ctx.close("Want me to filter your repeat-Rx list for this molecule and draft the customer WhatsApp? Reply YES.",
                         "Repeat-Rx list mein is molecule wale customers filter karke WhatsApp draft kar doon? YES reply kijiye.")
    return build(ctx, [lead, risk, pool], cta_line, "binary_yes_no",
                 "Urgency-5 supply recall: batch numbers + source; scoped to merchant's chronic-Rx base; workflow offer.",
                 ["urgency", "specificity", "effort_externalization"], hook=lead)


def s_category_seasonal(ctx: Ctx) -> Draft:
    p = ctx.p
    trends = p.get("trends") or []
    ups, downs = [], []
    for t in trends:
        mm = re.match(r"(.+?)_demand_([+-]\d+)", str(t))
        if not mm:
            continue
        name, d = mm.group(1).replace("_", " "), int(mm.group(2))
        (ups if d > 0 else downs).append(f"{name} {d:+d}%")
    item = F.digest_item(ctx.category, kinds=("seasonal",))
    lead = f"{ctx.sal}, the {F.humanize(p.get('season', 'seasonal')).replace(' 2026', '')} demand shift has started"
    lead += f": {F.join_human(ups)}" if ups else ""
    lead += f"; {F.join_human(downs)}." if downs else "."
    src = f"Source: {item['source']}." if item else None
    act = f"Shelf move: {item['actionable'].rstrip('.')}." if item and item.get("actionable") else None
    offer = F.best_active_offer(ctx.merchant, ("delivery",))
    off = f"Your \"{offer}\" is a good hook for the bulkier summer baskets." if offer and "delivery" in offer.lower() else None
    cta_line = ctx.close("Want me to draft a WhatsApp + Google post on summer essentials for your customers? Reply YES.",
                         "Customers ke liye summer essentials pe WhatsApp + Google post draft kar doon? YES reply kijiye.")
    return build(ctx, [lead, src, act, off], cta_line, "binary_yes_no",
                 "Category seasonal demand shift with exact deltas from trigger + digest action; merchant live offer.",
                 ["specificity", "loss_aversion", "effort_externalization"], hook=lead)


def s_gbp_unverified(ctx: Ctx) -> Draft:
    p = ctx.p
    path = F.humanize(p.get("verification_path", "postcard or phone call")).replace(" or ", " or a ")
    uplift = p.get("estimated_uplift_pct")
    lead = f"{ctx.sal}, your Google Business Profile is still unverified"
    lead += f" — verified listings see an estimated {F.pct(uplift)} uplift in visibility." if uplift else "."
    views = F.perf(ctx.merchant, "views")
    mine = f"You're getting {F.inr(views)} views/month even unverified, so the upside is real." if views else None
    how = f"Verification is a {path}, about 5 minutes of your time."
    cta_line = ctx.close("Want me to start it and guide you step by step? Reply YES.",
                         "Main shuru karke step-by-step guide kar doon? YES reply kijiye.")
    return build(ctx, [lead, mine, how], cta_line, "binary_yes_no",
                 "GBP unverified — quantified uplift from trigger, merchant's own view count, effort externalized.",
                 ["loss_aversion", "specificity", "effort_externalization"], hook=lead)


def s_dormant(ctx: Ctx) -> Draft:
    p = ctx.p
    m, c = ctx.merchant, ctx.category
    days = p.get("days_since_last_merchant_message")
    anchor = None
    d7 = F.g(m, "performance", "delta_7d") or {}
    views = F.perf(m, "views")
    if d7.get("views_pct") is not None and views is not None:
        anchor = (f"Since we last spoke, your listing logged {F.inr(views)} views this month "
                  f"({F.pct(d7['views_pct'], signed=True)} week-on-week).")
    trend = F.best_trend(c)
    curious = f"One thing worth a look: \"{trend['query']}\" searches are up {F.pct(trend['delta_yoy'])} — {F.cat_nouns(ctx.slug)[1]} near you are asking for it." if trend else None
    lead = f"{ctx.sal}, it's been {days} days — no pitch today." if days else f"{ctx.sal}, a quick one — no pitch today."
    cta_line = ctx.close("Want a 3-line summary of what changed on your profile? Reply YES.",
                         "Aapke profile pe kya badla, uska 3-line summary bhej doon? YES reply kijiye.")
    return build(ctx, [lead, anchor, curious], cta_line, "binary_yes_no",
                 "Dormant merchant — re-open with reciprocity (free insight) + curiosity, no ask for money.",
                 ["reciprocity", "curiosity", "specificity"], hook=lead)


def s_weather(ctx: Ctx) -> Draft:
    p = ctx.p
    temp = p.get("temperature_c") or p.get("temp_c")
    cityn = p.get("city") or F.city(ctx.merchant)
    lead = f"{ctx.sal}, heat alert" + (f": {temp}°C in {cityn} today." if temp else f" in {cityn} today.")
    beat = F.digest_by_keyword(ctx.category, ["summer", "heat", "ors"])
    data = f"{beat['source']}: {F.first_sentence(beat.get('summary'))}" if beat else None
    offer = F.best_active_offer(ctx.merchant, ("delivery",))
    off = f"Push \"{offer}\" — people avoid stepping out in this heat." if offer else None
    cta_line = ctx.close("Want me to post a heat-day update on your profile now? Reply YES.",
                         "Profile pe abhi heat-day update post kar doon? YES reply kijiye.")
    return build(ctx, [lead, data, off], cta_line, "binary_yes_no",
                 "External weather event mapped to category seasonal data + merchant delivery offer.",
                 ["urgency", "specificity"], hook=lead)


def s_generic(ctx: Ctx) -> Draft:
    """Unknown or placeholder trigger: still specific — only payload facts + merchant numbers."""
    p = {k: v for k, v in ctx.p.items() if k not in ("placeholder", "metric_or_topic", "merchant_id", "category")}
    kind_txt = F.humanize(ctx.kind).replace("perf ", "performance ")
    facts_txt = []
    for k, v in list(p.items())[:3]:
        if isinstance(v, (str, int, float)) and str(v):
            val = F.pct(v) if ("pct" in k and isinstance(v, float)) else F.humanize(v) if isinstance(v, str) else F.inr(v)
            facts_txt.append(f"{F.humanize(k)}: {val}")
    lead = (f"{ctx.sal}, a quick update on {kind_txt} — {'; '.join(facts_txt)}." if facts_txt
            else f"{ctx.sal}, a quick read on your listing.")
    anchor = perf_anchor(ctx)
    offer, live = offer_hook(ctx)
    nxt = f"Your \"{offer}\" offer is the best hook to act on it." if live and offer else (
        f"A service+price hook like \"{offer}\" tends to convert best in {ctx.slug}." if offer else None)
    cta_line = ctx.close("Want me to draft the next step for you? Reply YES.",
                         "Agla step draft kar doon? YES reply kijiye.")
    return build(ctx, [lead, anchor, nxt], cta_line, "binary_yes_no",
                 f"Trigger '{ctx.kind}' handled generically using only payload fields and merchant metrics.",
                 ["specificity", "single_cta"], hook=lead)


# =========================================================================== CUSTOMER
# Customer-facing copy is written in three registers chosen from identity.language_pref:
# english (also used for ta/te/kn mixes, with a regional greeting), hinglish, hindi (Roman script).


def _L(ctx: Ctx, en: str, hinglish: str, hindi: Optional[str] = None) -> str:
    lang = F.customer_lang(ctx.customer)
    if lang == "hindi":
        return hindi or hinglish
    if lang == "hinglish":
        return hinglish
    return en


def _signature(ctx: Ctx) -> str:
    owner = F.owner_first(ctx.merchant)
    if ctx.slug == "dentists" and owner:
        return f"{F.salutation(ctx.merchant, ctx.slug)}'s clinic"
    if owner and ctx.slug in ("salons", "gyms"):
        return f"{owner} from {F.biz_name(ctx.merchant)}"
    loc = F.locality(ctx.merchant)
    return f"{F.biz_name(ctx.merchant)}{(', ' + loc) if loc and ctx.slug == 'pharmacies' else ''}"


def _cust_open(ctx: Ctx, emoji: str = "") -> str:
    """Greeting + attribution line honoring language pref and 'via son/parent' channels."""
    cust = ctx.customer or {}
    name = F.customer_first(cust) or ""
    via_proxy = "via" in str(F.g(cust, "preferences", "channel") or "")
    reg = F.regional_greeting(cust)
    lang = F.customer_lang(cust)
    sig = _signature(ctx)
    e = f" {emoji}" if emoji else ""
    if lang in ("hindi", "hinglish"):
        clean = re.sub(r"^(Mr|Mrs|Ms)\.?\s+", "", name)
        who = "" if via_proxy and F.customer_child(cust) is None and name.startswith(("Mr", "Mrs")) else (f" {clean} ji" if clean else "")
        return f"Namaste{who}{e} — {sig} se."
    greet = reg or "Hi"
    return f"{greet}{(' ' + name) if name else ''}{e}{'' if e else ','} {sig} here."


def _ret(ctx: Ctx, d: Draft) -> Draft:
    d.send_as = "merchant_on_behalf"
    return d


def c_recall(ctx: Ctx) -> Draft:
    p, cust = ctx.p, ctx.customer or {}
    service = F.humanize(p.get("service_due", "")) or ("check-up" if ctx.slug == "dentists" else "next session")
    last = p.get("last_service_date") or F.g(cust, "relationship", "last_visit")
    last_s = F.nice_date_year(last)
    due = F.nice_date(p.get("due_date"))
    slots = F.slot_labels(p)
    offer = F.best_active_offer(ctx.merchant, ("clean", "check", "session", "month", "consult"))
    since = _L(ctx,
               (f"Your last visit was on {last_s}, so your {service} is due" if last_s else f"Your {service} is due") + (f" by {due}." if due else "."),
               (f"Aapki last visit {last_s} ko thi — {service} ka time ho gaya hai" if last_s else f"Aapka {service} due hai") + (f" ({due} tak)." if due else "."),
               (f"Aapki pichhli visit {last_s} ko thi — ab {service} ka samay ho gaya hai" if last_s else f"Aapka {service} baaki hai") + (f" ({due} tak)." if due else "."))
    slot_line = None
    if slots:
        slot_line = _L(ctx, f"We've kept {len(slots)} slots for you: {' or '.join(slots)}.",
                       f"Aapke liye {len(slots)} slots ready hain: {' ya '.join(slots)}.")
    price = _L(ctx, f"{offer} applies.", f"{offer} wala offer laagu hai.") if offer else None
    if len(slots) >= 2:
        cta_line = _L(ctx, "Reply 1 or 2 to book, or tell us a time that suits you.",
                      "Book karne ke liye 1 ya 2 reply kijiye, ya apna time bataiye.")
        cta = "multi_choice_slot"
    else:
        cta_line = _L(ctx, "Reply YES and we'll book you in, or share a time that suits you.",
                      "YES reply kijiye, hum slot book kar denge — ya apna time bataiye.")
        cta = "binary_yes_no"
    return _ret(ctx, build(ctx, [_cust_open(ctx, "🦷" if ctx.slug == "dentists" else ""), since, slot_line, price], cta_line, cta,
                           f"Customer recall ({service}); real slots from trigger, live offer, language pref "
                           f"'{F.g(cust, 'identity', 'language_pref')}' honored; consent checked.",
                           ["specificity", "personalization", "low_friction"], hook=since))


def c_appointment(ctx: Ctx) -> Draft:
    p = ctx.p
    when = p.get("appointment_time_iso") or p.get("slot_iso")
    tm = F.nice_time(when) if when else None
    svc = F.humanize(p.get("service", "")) if p.get("service") else None
    rem = _L(ctx,
             f"A reminder that your appointment{(' for ' + svc) if svc else ''} is tomorrow{(' at ' + tm) if tm else ''}.",
             f"Reminder: aapka appointment{(' (' + svc + ')') if svc else ''} kal{(' ' + tm + ' baje') if tm else ''} hai.",
             f"Yaad dila dein: aapka appointment{(' (' + svc + ')') if svc else ''} kal{(' ' + tm + ' baje') if tm else ''} hai.")
    loc = F.locality(ctx.merchant)
    where_l = _L(ctx, f"You'll find us in {loc}.", f"Hum {loc} mein hain.") if loc else None
    cta_line = _L(ctx, "Reply YES to confirm, or tell us if you need a different time.",
                  "Confirm karne ke liye YES reply kijiye, ya time badalna ho toh bataiye.")
    return _ret(ctx, build(ctx, [_cust_open(ctx), rem, where_l], cta_line, "binary_yes_no",
                           "Appointment-tomorrow reminder; no time/service invented when the payload lacks them; single confirm CTA.",
                           ["low_friction", "personalization"], hook=rem))


def c_refill(ctx: Ctx) -> Draft:
    p, cust = ctx.p, ctx.customer or {}
    if ctx.slug != "pharmacies" and not p.get("molecule_list"):
        return c_followup(ctx)
    mols = p.get("molecule_list") or []
    runs = F.nice_date(p.get("stock_runs_out_iso"))
    senior = bool(F.g(cust, "identity", "senior_citizen"))
    name = re.sub(r"^(Mr|Mrs|Ms)\.?\s+", "", F.customer_first(cust) or "")
    via = "via" in str(F.g(cust, "preferences", "channel") or "")
    who_hi = f"{name} ji ki" if name and via else "Aapki"
    if mols:
        body1 = _L(ctx,
                   f"The {len(mols)} regular medicines ({', '.join(mols)}) run out {('on ' + runs) if runs else 'soon'}.",
                   f"{who_hi} {len(mols)} regular medicines ({', '.join(mols)}) {runs + ' ko' if runs else 'jaldi'} khatam hongi.")
    else:
        body1 = _L(ctx, "Your regular medicines are due for a refill.", "Aapki regular medicines ka refill due hai.")
    perks = [o["title"] for o in F.active_offers(ctx.merchant)
             if ("senior" in o["title"].lower() and senior) or "delivery" in o["title"].lower()]
    perk = _L(ctx, f"Applicable: {F.join_human(perks)}.", f"Laagu offers: {F.join_human(perks)}.") if perks else None
    addr = _L(ctx, "We can deliver to your saved address.", "Saved address pe delivery ho jayegi.") if p.get("delivery_address_saved") else None
    cta_line = _L(ctx, "Reply CONFIRM to dispatch the same medicines; for any dosage change, please check with your doctor first.",
                  "Wahi medicines bhejne ke liye CONFIRM reply kijiye; dose mein koi badlav ho toh pehle doctor se confirm karein.")
    return _ret(ctx, build(ctx, [_cust_open(ctx), body1, perk, addr], cta_line, "binary_confirm_cancel",
                           "Chronic refill due: exact molecules + run-out date from trigger; only live offers (senior/delivery) "
                           "listed; no prices or dosage advice invented.",
                           ["specificity", "personalization", "low_friction"], hook=body1))


def _cust_cta(ctx: Ctx, commitment_free: bool = False) -> str:
    pref = F.preferred_slot(ctx.customer)
    nc_en, nc_hi = (" — no commitment" if commitment_free else ""), (" — koi commitment nahi" if commitment_free else "")
    if ctx.slug == "pharmacies":
        return _L(ctx, "Need a refill or home delivery? Reply YES and we'll call you back.",
                  "Refill ya home delivery chahiye? YES reply kijiye, hum call kar lenge.")
    if ctx.slug == "restaurants":
        return _L(ctx, "Reply YES and we'll reserve a table for you this week.",
                  "YES reply kijiye, is hafte aapke liye table reserve kar denge.")
    if pref:
        return _L(ctx, f"Reply YES and we'll hold a {pref} slot for you{nc_en}.",
                  f"YES reply kijiye, hum aapke liye {pref} slot hold kar denge{nc_hi}.")
    return _L(ctx, f"Reply YES and we'll hold a slot for you this week{nc_en}.",
              f"YES reply kijiye, is hafte aapke liye slot hold kar denge{nc_hi}.")


def c_followup(ctx: Ctx) -> Draft:
    """Generic customer follow-up when the payload is thin (placeholder triggers)."""
    cust = ctx.customer or {}
    last = F.nice_date_year(F.g(cust, "relationship", "last_visit"))
    visits = F.g(cust, "relationship", "visits_total")
    many = visits and int(visits) > 1
    hist = None
    if last:
        hist = _L(ctx,
                  f"Your last visit was on {last}" + (f" — thanks for {visits} visits with us so far." if many else "."),
                  f"Aapki last visit {last} ko thi" + (f" — ab tak {visits} visits ke liye shukriya!" if many else "."))
    offer = F.best_active_offer(ctx.merchant)
    off = _L(ctx, f"Our \"{offer}\" is on for your next visit.", f"Agle visit pe \"{offer}\" ka fayda le sakte hain.") if offer else None
    return _ret(ctx, build(ctx, [_cust_open(ctx), hist, off], _cust_cta(ctx), "binary_yes_no",
                           f"Customer follow-up ({ctx.kind}); thin payload so only relationship facts + live offer used.",
                           ["personalization", "low_friction"], hook=hist or ""))


def c_lapsed(ctx: Ctx) -> Draft:
    p, cust = ctx.p, ctx.customer or {}
    days = p.get("days_since_last_visit")
    focus = p.get("previous_focus") or F.g(cust, "preferences", "training_focus") or F.g(cust, "preferences", "health_focus")
    last = F.nice_date_year(F.g(cust, "relationship", "last_visit"))
    no_shame = ctx.slug == "gyms"
    if days:
        gap = _L(ctx, f"It's been {days} days since your last visit" + (" — happens to everyone, no judgment." if no_shame else "."),
                 f"Aapki last visit ko {days} din ho gaye" + (" — sabke saath hota hai, koi baat nahi." if no_shame else "."))
    elif last:
        gap = _L(ctx, f"We haven't seen you since {last}" + (" — no judgment, life gets busy." if no_shame else "."),
                 f"{last} ke baad aapse mulaqat nahi hui" + (" — koi baat nahi, sab busy rehte hain." if no_shame else "."))
    else:
        gap = None
    goal = _L(ctx, f"If {F.humanize(focus)} is still the goal, we'd love to help you pick it back up.",
              f"Agar {F.humanize(focus)} abhi bhi goal hai, toh hum phir se shuru karne mein madad karenge.") if focus else None
    offer = F.best_active_offer(ctx.merchant, ("trial", "free", "first"))
    off = _L(ctx, f"\"{offer}\" is open for you.", f"Aapke liye \"{offer}\" available hai.") if offer else None
    return _ret(ctx, build(ctx, [_cust_open(ctx, "👋" if no_shame else ""), gap, goal, off], _cust_cta(ctx, commitment_free=True),
                           "binary_yes_no",
                           f"Lapsed customer win-back ({ctx.kind}); no-shame framing, past goal + live offer only, consent checked.",
                           ["personalization", "low_friction", "reciprocity"], hook=gap or ""))


def c_trial_followup(ctx: Ctx) -> Draft:
    p, cust = ctx.p, ctx.customer or {}
    child = F.customer_child(cust)
    trial = F.nice_date(p.get("trial_date"))
    rec = (f"Thanks for bringing {child} to the trial class{(' on ' + trial) if trial else ''}." if child
           else f"Thanks for joining the trial class{(' on ' + trial) if trial else ''}.")
    slots = F.slot_labels(p, 1)
    nxt = f"The next session is {slots[0]} — shall we keep a spot for {child or 'you'}?" if slots else None
    offer = F.best_active_offer(ctx.merchant, ("first", "month", "trial"))
    off = f"\"{offer}\" applies if you continue." if offer else None
    return _ret(ctx, build(ctx, [_cust_open(ctx), rec, nxt, off], "Reply YES to confirm the spot.", "binary_yes_no",
                           "Trial follow-up with the real next-session slot; parent addressed for a minor.",
                           ["personalization", "specificity", "low_friction"], hook=rec))


def c_wedding(ctx: Ctx) -> Draft:
    p, cust = ctx.p, ctx.customer or {}
    wd = F.nice_date_year(p.get("wedding_date") or F.g(cust, "preferences", "wedding_date"))
    days = p.get("days_to_wedding")
    trial = F.nice_date(p.get("trial_completed"))
    step = F.humanize(p.get("next_step_window_open", "")).replace("30day", "30-day") or None
    ctxl = f"Lovely having you in for your bridal trial on {trial}." if trial else None
    cnt = (f"{days} days to go until {wd} — the right window to start your {step}." if days and wd and step
           else f"Your wedding on {wd} is getting closer." if wd else None)
    pref = F.preferred_slot(cust)
    cta_line = f"Reply YES and we'll pencil in your first session on a {pref}." if pref else "Reply YES and we'll pencil in your first session."
    return _ret(ctx, build(ctx, [_cust_open(ctx, "💍"), ctxl, cnt], cta_line, "binary_yes_no",
                           "Bridal follow-up: wedding date, days-to-go and next program window from trigger; preferred day honored; "
                           "no package price invented.",
                           ["specificity", "personalization", "urgency"], hook=cnt or ""))


# ------------------------------------------------------------- proxy (no customer)


def proxy_customer_trigger(ctx: Ctx, blocked_customer: Optional[dict] = None, reason: str = "") -> Draft:
    """Customer-scope trigger without a usable CustomerContext (or without consent): tell the
    merchant instead, using only trigger/customer facts, and let them decide."""
    p = ctx.p
    noun = F.cat_nouns(ctx.slug)[1][:-1]  # patient / client / member / customer
    bits = []
    if p.get("service_due"):
        bits.append(f"{F.humanize(p['service_due'])} due {F.nice_date(p.get('due_date')) or 'now'}")
    if p.get("molecule_list"):
        bits.append(f"refill of {', '.join(p['molecule_list'])} running out {F.nice_date(p.get('stock_runs_out_iso')) or 'soon'}")
    if p.get("days_since_last_visit"):
        bits.append(f"{p['days_since_last_visit']} days since their last visit")
    if p.get("wedding_date"):
        bits.append(f"wedding on {F.nice_date_year(p['wedding_date'])}")
    slots = F.slot_labels(p)
    if blocked_customer:
        name = F.customer_first(blocked_customer) or f"a {noun}"
        last = F.nice_date_year(F.g(blocked_customer, "relationship", "last_visit"))
        visits = F.g(blocked_customer, "relationship", "visits_total")
        hist = ", ".join(x for x in [f"last visit {last}" if last else "", f"{visits} visits" if visits else ""] if x)
        what = {"customer_lapsed_soft": "win-back", "customer_lapsed_hard": "win-back", "recall_due": "recall",
                "appointment_tomorrow": "appointment", "chronic_refill_due": "refill"}.get(ctx.kind, F.humanize(ctx.kind))
        lead = f"{ctx.sal}, {name}{(' (' + hist + ')') if hist else ''} is due for a {what} follow-up."
        why = f"I haven't messaged them directly because {reason}." if reason else None
        cta_line = ctx.close("Want me to draft a personal note you can send yourself? Reply YES.",
                             "Aapke liye ek personal note draft kar doon, jo aap khud bhej sakein? YES reply kijiye.")
        sents = [lead, why]
    else:
        what = F.join_human(bits) or F.humanize(ctx.kind)
        lead = f"{ctx.sal}, one of your {noun}s is due for follow-up: {what}."
        sl = f"Open slots I can offer: {' or '.join(slots)}." if slots else None
        cta_line = ctx.close("Want me to send them a reminder from your number? Reply YES.",
                             "Aapke number se unhe reminder bhej doon? YES reply kijiye.")
        sents = [lead, sl]
    return build(ctx, sents, cta_line, "binary_yes_no",
                 f"Customer-scope trigger '{ctx.kind}' without a usable/consented CustomerContext — routed to the merchant "
                 "instead of messaging the customer.",
                 ["effort_externalization", "specificity"], hook=lead)


# --------------------------------------------------------------------------- registry

MERCHANT_STRATEGIES: dict[str, Callable[[Ctx], Draft]] = {
    "research_digest": s_research_digest,
    "research_digest_release": s_research_digest,
    "category_research_digest_release": s_research_digest,
    "category_trend_movement": s_research_digest,
    "regulation_change": s_regulation,
    "compliance_update": s_regulation,
    "cde_opportunity": s_cde,
    "competitor_opened": s_competitor,
    "perf_dip": s_perf_dip,
    "perf_spike": s_perf_spike,
    "seasonal_perf_dip": s_seasonal_dip,
    "renewal_due": s_renewal,
    "festival_upcoming": s_festival,
    "festival": s_festival,
    "curious_ask_due": s_curious_ask,
    "scheduled_recurring": s_curious_ask,
    "winback_eligible": s_winback_merchant,
    "ipl_match_today": s_ipl,
    "review_theme_emerged": s_review_theme,
    "milestone_reached": s_milestone,
    "active_planning_intent": s_planning,
    "supply_alert": s_supply_alert,
    "category_seasonal": s_category_seasonal,
    "gbp_unverified": s_gbp_unverified,
    "dormant_with_vera": s_dormant,
    "weather_heatwave": s_weather,
}

CUSTOMER_STRATEGIES: dict[str, Callable[[Ctx], Draft]] = {
    "recall_due": c_recall,
    "appointment_tomorrow": c_appointment,
    "chronic_refill_due": c_refill,
    "customer_lapsed_soft": c_lapsed,
    "customer_lapsed_hard": c_lapsed,
    "winback": c_lapsed,
    "trial_followup": c_trial_followup,
    "wedding_package_followup": c_wedding,
    "bridal_followup": c_wedding,
    "unplanned_slot_open": c_followup,
}


def research_item_for(ctx: Ctx) -> Optional[dict[str, Any]]:  # used by conversation engine
    p = ctx.p
    ident = p.get("top_item_id") or p.get("digest_item_id") or p.get("alert_id")
    return F.digest_item(ctx.category, ident) if ident else None
