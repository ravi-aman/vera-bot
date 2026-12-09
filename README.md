# Vera+ — magicpin merchant-engagement bot

**Approach.** `compose(category, merchant, trigger, customer?)` is a deterministic, fact-grounded composer. Routing, consent, suppression and validation are plain Python; prose is per-trigger-kind strategy code (36 trigger-kind names incl. aliases, plus a generic fallback that uses only payload fields). Each message follows the same pattern. It opens on a verifiable anchor: a number, date, source citation or batch ID. Then it applies the anchor to *this* merchant using their own metrics, live offers, review themes and peer gaps. It adds one judgment call, for example "skip the dine-in IPL promo on a Sunday, push delivery". It ends with a single low-friction CTA. Language follows `identity.languages` (Hinglish CTA when Hindi isn't behind a regional language) and the customer's `language_pref` (English / Hinglish / Roman-script Hindi).

**Safety.** Every body passes a validator: no URLs, no taboo vocabulary, no snake_case or internal jargon. A test checks that **every number in all 100 expanded-trigger messages traces back to the input contexts**. Expired offers are never used. A customer is messaged only when there is a recorded opt-in, consent scope and reminder opt-in; otherwise the trigger is routed to the merchant as an approval request. An optional temperature-0 LLM rewrite (NVIDIA NIM by default, any OpenAI-compatible API) is accepted only if it adds no new numbers, keeps the CTA, and adds no taboo words or URLs. Otherwise the template is kept.

**Tick.** Only judge-listed triggers are considered. Suppression keys are respected, and so are merchant and customer opt-outs. Triggers are ranked by urgency plus a boost for time-critical kinds. At most **one merchant-facing message per merchant per tick** is sent (restraint over spam); deferred triggers are not suppressed, so they can still go out on a later tick. The cap is 20 actions, composed in parallel under an 8s budget (about 15ms in practice).

**Replies.** Intents are checked in this order: opt-out, auto-reply, hostile, commit, later/decline, off-topic, question, neutral.
- Auto-replies follow a ladder counted per conversation *and* per merchant: nudge the owner, wait 24h, end.
- A commitment ("ok let's do it") switches straight to execution: the deliverable plus a CONFIRM. The bot never re-qualifies.
- Abuse gets one apology plus a STOP path; repeated abuse ends the conversation. GST and similar requests are declined and the thread is redirected.
- Questions are answered only from stored context ("I don't have that, so I won't guess").
- No body is ever repeated within a conversation.

**Tradeoffs.** Templates over free generation buy determinism, under 5ms latency and zero hallucination. The cost is some surface variety, which the optional LLM rewrite restores. Restraint (one message per merchant per tick) may score fewer messages but avoids spam penalties. Expiry: the local simulator sends wall-clock `now` while the seed triggers expired in April 2026. So by default the judge's `available_triggers` is treated as authoritative; `EXPIRY_POLICY=strict` enforces `expires_at`.

**Spec conflicts, and the choice made.** URLs: allowed in the brief, -3 in the examples, so they are never sent. Same-version re-push returns 409 `stale_version`, as in the examples. Timeouts: the shortest budget (10s) is the target. The simulator's auto-reply test uses a new `conversation_id` per turn, so the ladder also counts per merchant.

**Context that would help most.** Real appointment slots and service-level prices per merchant. Customer-level consent scopes mapped to trigger kinds. Payloads for generated triggers, which are currently `{"placeholder": true}`. Locality-level search and competitor data.

**Run.** `pip install -r requirements.txt` → `uvicorn main:app --port 8080` → `python scripts/run_judge.py` (official simulator) · `pytest -q` · `python scripts/generate_submission.py` writes `submission.jsonl` (T01–T30, selected exactly like the official `write_test_pairs`, expanded in memory because the generator's file paths exceed Windows MAX_PATH).
