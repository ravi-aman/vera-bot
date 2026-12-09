"""Multi-turn reply engine (POST /v1/reply).

Deterministic intent routing, highest precedence first:
  opt_out    -> end (+ suppress merchant/customer for the rest of the test)
  auto_reply -> ladder per conversation AND per merchant: 1st nudge-for-owner, 2nd wait 24h, 3rd end
  hostile    -> 1st: short apology + STOP path; repeat: end
  commit     -> ACTION mode immediately (never re-qualify): execute / confirm next concrete step
  decline    -> "later/busy" -> wait; "no" -> end
  off_topic  -> polite decline + redirect to the original thread
  question   -> answer from context only (no invention), then one CTA
  neutral    -> acknowledge (curious-ask answers are treated as the answer) + one CTA
Every outgoing body is checked against the conversation's previous bodies (anti-repetition).
"""
from __future__ import annotations

import re
from typing import Any, Optional

from . import facts as F
from .store import Store
from .strategies import Ctx, research_item_for
from .validator import QUALIFYING, sanitize

# ------------------------------------------------------------------ classification

OPT_OUT = re.compile(
    r"\b(stop|unsubscribe|opt[\s-]?out|remove me|block you|do not (message|contact|text)|don'?t (message|contact|text|send)|"
    r"no more (messages|msgs)|leave me alone|band karo|band kar do|mat bhejo|message mat|msg mat|"
    r"not interested|no interest|interested nahi|nahi chahiye kuch)\b", re.I)
AUTO_REPLY = re.compile(
    r"(thank(s| you) for (contacting|reaching|your message|messaging)|our team will (respond|get back|contact|reply)|"
    r"will (get back|respond|revert) (to you )?(shortly|soon|asap)|we('| a)re (currently )?(closed|unavailable|away)|"
    r"automated (assistant|message|reply|response)|auto[- ]?reply|out of office|business hours|"
    r"jaankari ke liye.*shukriya|team tak pahuncha|aapka sandesh mil gaya|hum jald hi)", re.I)
HOSTILE = re.compile(
    r"\b(useless|spam|spamming|idiot|stupid|nonsense|bakwas|faltu|bekar|shut up|irritat\w*|bother\w*|harass\w*|"
    r"fraud|scam|waste of (my )?time|pagal|bewakoof|chup|get lost|rubbish|bullshit|annoying)\b", re.I)
COMMIT = re.compile(
    r"^\s*(yes|yeah|yep|yup|ya|haan|han|ha|ji|ji haan|ok|okay|okk|sure|done|confirm(ed)?|go ahead|proceed|"
    r"let'?s do it|lets do it|do it|please do|pls do|send( it)?|chalo|kar do|karo|theek hai|thik hai|"
    r"bilkul|perfect|great|sounds good|interested|i want|want to join|sign me up|book( it)?|1|2|👍)\b", re.I)
COMMIT_ANY = re.compile(r"\b(let'?s do it|go ahead|i want to join|judna hai|join karna|sign me up|kar do|please proceed)\b", re.I)
LATER = re.compile(r"\b(later|busy|not now|abhi nahi|baad mein|baad me|kal baat|tomorrow|next week|call later|in a meeting|driving)\b", re.I)
DECLINE = re.compile(r"^\s*((ji|haan ji)\s+)?(no|nope|nahi|nahin|na|no thanks|no thank you|not needed|zaroorat nahi)\b", re.I)
OFF_TOPIC = re.compile(
    r"\b(gst|income tax|itr|tax filing|loan|insurance|visa|passport|cricket score|stock tips?|shares?|crypto|"
    r"recipe|horoscope|politics|election|laptop repair|electricity bill|rent agreement|lawyer|court case|ca ki)\b", re.I)
QUESTION = re.compile(r"(\?|^\s*(what|how|why|when|where|which|who|can|could|is|are|does|do|kya|kaise|kitna|kitne|kab|kahan|kaun)\b)", re.I)
HINDI_MARKERS = re.compile(
    r"([ऀ-ॿ]|\b(hai|haan|nahi|nahin|kya|karo|kar|mujhe|aap|theek|thik|chahiye|bhai|kaise|kitna|kitne|"
    r"karna|hoga|batao|bataiye|abhi|baad|kal|accha|acha|hum|mera|meri)\b)", re.I)


def norm(msg: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", msg.lower())).strip()


def classify(msg: str, prev_inbound: list[str]) -> str:
    m = msg.strip()
    if not m:
        return "neutral"
    if OPT_OUT.search(m):
        return "opt_out"
    if AUTO_REPLY.search(m):
        return "auto_reply"
    # verbatim repetition (3rd identical inbound) of a non-actionable message = canned reply
    repeats = sum(1 for p in prev_inbound if norm(p) == norm(m))
    if repeats >= 2 and len(m) > 20 and not (COMMIT.search(m) or COMMIT_ANY.search(m) or QUESTION.search(m)):
        return "auto_reply"
    if HOSTILE.search(m):
        return "hostile"
    if OFF_TOPIC.search(m):
        return "off_topic"
    if COMMIT_ANY.search(m):
        return "commit"
    if COMMIT.search(m) and not re.search(r"\b(nahi|nahin|not|don'?t|mat)\b", m, re.I):
        return "commit"
    if LATER.search(m):
        return "later"
    if DECLINE.search(m):
        return "decline"
    if QUESTION.search(m):
        return "question"
    return "neutral"


def is_hinglish(msg: str, default: bool) -> bool:
    words = re.findall(r"\w+", msg)
    if len(words) <= 2 and not re.search(r"[ऀ-ॿ]", msg):
        return default  # "ok" / "yes" carry no language signal
    return bool(HINDI_MARKERS.search(msg))


# ------------------------------------------------------------------ topic copy

TOPIC = {
    # kind: (topic noun, action deliverable)
    "research_digest": ("the research summary", "the 2-minute summary + a patient WhatsApp draft"),
    "regulation_change": ("the compliance update", "the 1-page audit checklist"),
    "cde_opportunity": ("the CDE session", "your seat + a reminder"),
    "competitor_opened": ("the new competitor nearby", "a Google post leading with your strength"),
    "perf_dip": ("your recent dip", "the fix for your listing"),
    "perf_spike": ("this week's spike", "a follow-up post to keep the momentum"),
    "seasonal_perf_dip": ("the seasonal dip", "a 4-week member attendance challenge"),
    "renewal_due": ("your plan renewal", "the renewal link"),
    "festival_upcoming": ("the festival plan", "the festival post + WhatsApp blurb"),
    "curious_ask_due": ("this week's top service", "a Google post + a ready price reply"),
    "winback_eligible": ("winning back lapsed customers", "the win-back message"),
    "ipl_match_today": ("tonight's match", "the delivery banner + Insta story"),
    "review_theme_emerged": ("the review pattern", "a polite reply for those reviews"),
    "milestone_reached": ("your review milestone", "the review-request WhatsApp"),
    "active_planning_intent": ("the plan we drafted", "the final version for publishing"),
    "supply_alert": ("the batch recall", "the affected-customer list + WhatsApp note"),
    "category_seasonal": ("the seasonal demand shift", "the summer-essentials post + WhatsApp"),
    "gbp_unverified": ("verifying your Google profile", "the verification steps"),
    "dormant_with_vera": ("your profile", "a 3-line summary of what changed"),
}
DEFAULT_TOPIC = ("your listing", "a fresh Google post for your profile")


def topic_for(kind: Optional[str]) -> tuple[str, str]:
    return TOPIC.get(kind or "", DEFAULT_TOPIC)


# ------------------------------------------------------------------ engine


class ReplyEngine:
    def __init__(self, store: Store):
        self.store = store

    # -------------------------------------------------------------- helpers
    def _state(self, req: dict) -> dict[str, Any]:
        cid = req["conversation_id"]
        st = self.store.conversations.get(cid)
        if st is None:
            st = {"merchant_id": req.get("merchant_id"), "customer_id": req.get("customer_id"), "trigger_id": None,
                  "kind": None, "send_as": "merchant_on_behalf" if req.get("from_role") == "customer" else "vera",
                  "sent_bodies": [], "turns": [], "stage": "unknown", "auto_replies": 0, "hostile": 0,
                  "ended": False, "action_steps": 0}
            self.store.conversations[cid] = st
        if not st.get("merchant_id") and req.get("merchant_id"):
            st["merchant_id"] = req["merchant_id"]
        return st

    def _ctx(self, st: dict) -> Ctx:
        merchant = self.store.get("merchant", st.get("merchant_id")) or {"merchant_id": st.get("merchant_id"), "identity": {}}
        slug = merchant.get("category_slug", "")
        category = self.store.get("category", slug) or {"slug": slug}
        trigger = self.store.get("trigger", st.get("trigger_id")) or {"kind": st.get("kind") or "generic", "payload": {}}
        customer = self.store.get("customer", st.get("customer_id")) if st.get("customer_id") else None
        return Ctx(category, merchant, trigger, customer)

    def _send(self, st: dict, ctx: Ctx, body: str, cta: str, rationale: str, alt: Optional[str] = None) -> dict:
        body = sanitize(body, F.taboo_list(ctx.category))
        if body in st["sent_bodies"] and alt:
            body = sanitize(alt, F.taboo_list(ctx.category))
        if body in st["sent_bodies"]:
            return {"action": "wait", "wait_seconds": 3600,
                    "rationale": "Next message would repeat an earlier one verbatim; backing off instead of repeating."}
        st["sent_bodies"].append(body)
        st["turns"].append({"from": "bot", "body": body})
        return {"action": "send", "body": body, "cta": cta, "rationale": rationale}

    def _end(self, st: dict, rationale: str) -> dict:
        st["ended"] = True
        st["stage"] = "ended"
        return {"action": "end", "rationale": rationale}

    # -------------------------------------------------------------- main
    def respond(self, req: dict) -> dict:
        with self.store.lock:
            st = self._state(req)
            if st.get("ended"):
                return {"action": "end", "rationale": "Conversation already closed; not re-engaging."}
            msg = str(req.get("message") or "")
            role = req.get("from_role") or "merchant"
            prev_inbound = [t["body"] for t in st["turns"] if t["from"] != "bot"]
            st["turns"].append({"from": role, "body": msg})
            intent = classify(msg, prev_inbound)
            ctx = self._ctx(st)
            hi = is_hinglish(msg, F.uses_hinglish(ctx.merchant)) if role == "merchant" else F.customer_lang(ctx.customer) != "english"
            if intent != "auto_reply":
                st["auto_replies"] = 0
                if st.get("merchant_id"):
                    self.store.merchant_auto_replies.pop(st["merchant_id"], None)
            out = self._route(intent, st, ctx, msg, role, hi)
            self.store.persist_runtime()
            return out

    def _route(self, intent: str, st: dict, ctx: Ctx, msg: str, role: str, hi: bool) -> dict:
        L = (lambda en, hn: hn if hi else en)
        sal = ctx.sal if ctx.merchant.get("identity") else "there"
        topic, deliverable = topic_for(st.get("kind"))
        mid = st.get("merchant_id")

        # 1 ---------------------------------------------------------- opt-out
        if intent == "opt_out":
            if role == "customer" and st.get("customer_id"):
                self.store.opted_out_customers.add(st["customer_id"])
            elif mid:
                self.store.opted_out_merchants.add(mid)
            return self._end(st, "Explicit opt-out / not-interested. Ending the conversation and suppressing further "
                                 "proactive messages to this contact for the rest of the test.")

        # 2 ---------------------------------------------------------- auto-reply ladder
        if intent == "auto_reply":
            st["auto_replies"] = st.get("auto_replies", 0) + 1
            n = st["auto_replies"]
            if mid:
                rec = self.store.merchant_auto_replies.get(mid)
                key = norm(msg)[:80]
                if rec and rec["text"] == key:
                    rec["count"] += 1
                else:
                    rec = {"text": key, "count": 1}
                self.store.merchant_auto_replies[mid] = rec
                n = max(n, rec["count"])
            if n == 1:
                owner = F.owner_first(ctx.merchant) or "the owner"
                return self._send(st, ctx,
                                  L(f"Looks like an auto-reply 🙂 No rush — when {owner} sees this, just reply YES and I'll send {deliverable}.",
                                    f"Lagta hai yeh auto-reply hai 🙂 Koi jaldi nahi — jab {owner} dekhein, bas YES reply kar dijiye, main {deliverable} bhej doongi."),
                                  "binary_yes_no",
                                  "Detected WhatsApp Business auto-reply (canned phrasing). One explicit, owner-directed prompt; "
                                  "will back off if it repeats.")
            if n == 2:
                return {"action": "wait", "wait_seconds": 86400,
                        "rationale": "Same auto-reply again — owner isn't at the phone. Waiting 24h instead of burning turns."}
            return self._end(st, f"Auto-reply received {n} times with no human response; closing gracefully to avoid spam.")

        # 3 ---------------------------------------------------------- hostile
        if intent == "hostile":
            st["hostile"] = st.get("hostile", 0) + 1
            if st["hostile"] >= 2:
                if mid:
                    self.store.opted_out_merchants.add(mid)
                return self._end(st, "Repeated frustration from the merchant; exiting and suppressing further outreach.")
            return self._send(st, ctx,
                              L(f"Sorry for the bother, {sal} — I won't push. I'll only follow up on {topic} if it's useful to you; reply STOP and I won't message again.",
                                f"Maaf kijiye {sal}, pareshaan karne ka irada nahi tha. {topic} pe tabhi aage badhungi jab aapko kaam ka lage — STOP reply karenge toh main message nahi karungi."),
                              "none", "Merchant frustrated: apologise once, no pitch, give a clear opt-out path.")

        # 4 ---------------------------------------------------------- customer replies
        if role == "customer":
            return self._customer(intent, st, ctx, msg, L)

        # 5 ---------------------------------------------------------- commit -> action mode
        if intent == "commit":
            return self._action(st, ctx, msg, L, sal, topic, deliverable)

        # 6 ---------------------------------------------------------- later / decline
        if intent == "later":
            secs = 86400 if re.search(r"tomorrow|kal|next week", msg, re.I) else 14400
            return {"action": "wait", "wait_seconds": secs, "rationale": f"Merchant asked for time; backing off {secs // 3600}h."}
        if intent == "decline":
            return self._end(st, "Merchant declined; closing politely without a further pitch.")

        # 7 ---------------------------------------------------------- off-topic
        if intent == "off_topic":
            thing = re.search(OFF_TOPIC, msg).group(0)
            return self._send(st, ctx,
                              L(f"{thing.upper() if len(thing) <= 3 else thing.capitalize()} is outside what I can help with — your CA or accountant is the right person for that. "
                                f"Back to {topic}: reply YES and I'll send {deliverable}.",
                                f"{thing.upper() if len(thing) <= 3 else thing.capitalize()} mere scope se bahar hai — uske liye aapke CA sahi rahenge. "
                                f"{topic} pe wapas aate hain: YES reply kijiye, main {deliverable} bhej doongi."),
                              "binary_yes_no", "Out-of-scope request politely declined; redirected to the original thread with one CTA.")

        # 8 ---------------------------------------------------------- question
        if intent == "question":
            return self._answer(st, ctx, msg, L, sal, topic, deliverable)

        # 9 ---------------------------------------------------------- neutral / info shared
        if st.get("kind") in ("curious_ask_due", "scheduled_recurring") and len(msg.split()) <= 12:
            ans = msg.strip().rstrip(".!")
            st["stage"] = "executing"
            st["action_steps"] = st.get("action_steps", 0) + 1
            return self._send(st, ctx,
                              L(f"Got it — \"{ans}\". Drafting the Google post around it now, plus a 4-line price reply you can paste when customers ask. Sending both here in a minute for your OK.",
                                f"Samajh gayi — \"{ans}\". Iske around Google post draft kar rahi hoon, saath mein 4-line price reply bhi. Ek minute mein dono yahin bhej rahi hoon."),
                              "none", "Merchant answered the curious-ask; moved straight to delivering the promised artifact.")
        return self._send(st, ctx,
                          L(f"Noted, thanks {sal}. Whenever you're ready, reply YES and I'll send {deliverable}.",
                            f"Noted, shukriya {sal}. Jab ready hon, YES reply kijiye — main {deliverable} bhej doongi."),
                          "binary_yes_no", "Neutral reply; acknowledged and restated a single low-friction CTA.",
                          alt=L(f"All good. One YES from you and {deliverable} is on its way.",
                                f"Theek hai. Aapka ek YES aur {deliverable} aapke paas."))

    # -------------------------------------------------------------- action mode
    def _action(self, st: dict, ctx: Ctx, msg: str, L, sal: str, topic: str, deliverable: str) -> dict:
        step = st.get("action_steps", 0)
        st["action_steps"] = step + 1
        st["stage"] = "executing"
        kind = st.get("kind")
        if step == 0:
            detail = self._deliverable_detail(ctx, kind, L)
            body = L(f"Done — on it. {detail} Next: reply CONFIRM and I'll publish/send it right away.",
                     f"Ho gaya — kaam shuru. {detail} Next: CONFIRM reply kijiye, main turant publish/send kar doongi.")
            return self._send(st, ctx, body, "binary_confirm_cancel",
                              "Merchant committed — switched from pitch to execution immediately (no qualifying question); "
                              "delivered the concrete artifact and a single CONFIRM to finish.")
        if step == 1:
            body = L(f"Confirmed ✅ {deliverable[0].upper() + deliverable[1:]} is going live now. I'll share how it performs in 7 days — nothing else needed from you.",
                     f"Confirmed ✅ {deliverable} ab live ho raha hai. 7 din mein results share karungi — aapko aur kuch nahi karna.")
            st["stage"] = "done"
            return self._send(st, ctx, body, "none", "Second confirmation — task executed; closing the loop with a results follow-up.")
        return self._end(st, "Task already executed and confirmed; ending to avoid over-messaging.")

    def _deliverable_detail(self, ctx: Ctx, kind: Optional[str], L) -> str:
        m, c, p = ctx.merchant, ctx.category, ctx.p
        if kind in ("research_digest", "regulation_change", "supply_alert", "cde_opportunity"):
            item = research_item_for(ctx)
            if item:
                act = item.get("actionable")
                return L(f"Here's the gist from {item.get('source')}: {F.first_sentence(item.get('summary'))}"
                         + (f" Recommended step: {act.rstrip('.')}." if act else ""),
                         f"{item.get('source')} ka saar: {F.first_sentence(item.get('summary'))}"
                         + (f" Suggested step: {act.rstrip('.')}." if act else ""))
        if kind == "renewal_due":
            amt = p.get("renewal_amount")
            return L(f"Renewal link for your {p.get('plan', 'current')} plan" + (f" (₹{F.inr(amt)})" if amt else "") + " is ready.",
                     f"Aapke {p.get('plan', 'current')} plan ka renewal link" + (f" (₹{F.inr(amt)})" if amt else "") + " ready hai.")
        if kind == "ipl_match_today":
            offer = F.best_active_offer(m) or "your match-night offer"
            return L(f"Drafting the delivery banner around \"{offer}\" plus a 15-second Insta story.",
                     f"\"{offer}\" pe delivery banner aur 15-second Insta story draft ho rahi hai.")
        offer = F.best_active_offer(m)
        pos = F.top_positive_theme(m)
        if offer:
            return L(f"Drafting it around your \"{offer}\" offer" + (f" and the {F.humanize(pos['theme'])} your reviews praise." if pos else "."),
                     f"Draft aapke \"{offer}\" offer" + (f" aur reviews mein tareef wale {F.humanize(pos['theme'])} ke around bana rahi hoon." if pos else " ke around bana rahi hoon."))
        if pos:
            return L(f"Drafting it around the {F.humanize(pos['theme'])} your reviews keep praising.",
                     f"Draft reviews mein tareef wale {F.humanize(pos['theme'])} ke around bana rahi hoon.")
        return L("Drafting it now from your profile data.", "Aapke profile data se draft bana rahi hoon.")

    # -------------------------------------------------------------- questions
    def _answer(self, st: dict, ctx: Ctx, msg: str, L, sal: str, topic: str, deliverable: str) -> dict:
        low = msg.lower()
        m, p = ctx.merchant, ctx.p
        item = research_item_for(ctx)
        ans: Optional[str] = None
        if re.search(r"price|cost|kitna|charge|fee|kitne ka|rate", low):
            if st.get("kind") == "renewal_due" and p.get("renewal_amount"):
                ans = L(f"The renewal is ₹{F.inr(p['renewal_amount'])} for the {p.get('plan', 'current')} plan.",
                        f"Renewal ₹{F.inr(p['renewal_amount'])} hai ({p.get('plan', 'current')} plan).")
            elif F.active_offers(m):
                titles = ", ".join(o["title"] for o in F.active_offers(m))
                ans = L(f"Your live offers are: {titles}.", f"Aapke live offers: {titles}.")
            else:
                ans = L("I don't have a price on record for that, so I won't guess.", "Iska price mere paas record mein nahi hai, isliye guess nahi karungi.")
        elif re.search(r"source|proof|kahan se|where.*(from|read)|study|paper|link", low) and item:
            ans = L(f"Source: {item.get('source')} — \"{item.get('title')}\".", f"Source: {item.get('source')} — \"{item.get('title')}\".")
        elif re.search(r"who are you|what is vera|kaun ho|aap kaun", low):
            ans = L("I'm Vera, magicpin's assistant — I help with your Google profile, offers and customer messages.",
                    "Main Vera hoon, magicpin ki assistant — Google profile, offers aur customer messages mein madad karti hoon.")
        elif re.search(r"how many|kitne|numbers|stats|performance|views|calls", low):
            v, cl = F.perf(m, "views"), F.perf(m, "calls")
            if v is not None and cl is not None:
                ans = L(f"Last 30 days: {F.inr(v)} profile views and {F.inr(cl)} calls.",
                        f"Pichhle 30 din: {F.inr(v)} profile views aur {F.inr(cl)} calls.")
        elif re.search(r"look like|how|kaise|details|what will|what would|plan", low):
            ans = self._deliverable_detail(ctx, st.get("kind"), L)
        if not ans:
            ans = L("Good question — I don't have that detail in your account data, so I won't guess.",
                    "Accha sawaal — yeh detail mere paas aapke account data mein nahi hai, isliye guess nahi karungi.")
        body = L(f"{ans} Reply YES and I'll send {deliverable}.", f"{ans} YES reply kijiye, main {deliverable} bhej doongi.")
        return self._send(st, ctx, body, "binary_yes_no",
                          "Answered strictly from stored context (no invented facts), then one CTA back to the thread.",
                          alt=L(f"{ans} Say the word and {deliverable} comes next.", f"{ans} Aap bolein toh {deliverable} agla step hai."))

    # -------------------------------------------------------------- customer side
    def _customer(self, intent: str, st: dict, ctx: Ctx, msg: str, L) -> dict:
        slots = F.slot_labels(ctx.p)
        if intent == "commit":
            pick = None
            mm = re.match(r"\s*([12])\b", msg)
            if mm and len(slots) >= int(mm.group(1)):
                pick = slots[int(mm.group(1)) - 1]
            st["stage"] = "done"
            body = (L(f"Booked ✅ {pick} is confirmed. See you then — reply here if anything changes.",
                      f"Booked ✅ {pick} confirm ho gaya. Milte hain — kuch badle toh yahin reply kijiye.") if pick else
                    L("Thank you! Noted ✅ The team will confirm the details here shortly.",
                      "Shukriya! Noted ✅ Team jaldi hi yahin details confirm karegi."))
            return self._send(st, ctx, body, "none", "Customer accepted; confirmed the booking/action without extra questions.")
        if intent in ("later", "decline"):
            return self._end(st, "Customer declined or deferred; not pushing further.")
        if intent == "question":
            return self._send(st, ctx,
                              L("Good question — let me get the team to confirm that for you here shortly.",
                                "Accha sawaal — team jaldi hi yahin confirm kar degi."),
                              "none", "Customer question routed to the merchant team instead of guessing.")
        return self._send(st, ctx, L("Thanks for your reply! The team will get back to you here shortly.",
                                     "Reply ke liye shukriya! Team jaldi hi yahin jawab degi."),
                          "none", "Customer reply acknowledged; handing to merchant team.")


def contains_qualifying(text: str) -> bool:
    return any(q in text.lower() for q in QUALIFYING)
