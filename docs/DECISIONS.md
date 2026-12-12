# DECISIONS.md: architecture decision records

Short records of choices that are expensive to reverse. Format: context, decision, consequences. Add a new ADR instead of editing an accepted one; mark the old one "Superseded by ADR-0xx".

---

## ADR-001 Two services: Next.js web and a Python voice service

- **Context:** Real-time telephony audio, Pipecat and Sarvam's maintained integrations are Python. The UI needs a modern React stack and SEO for the landing page.
- **Decision:** `apps/web` (Next.js) and `apps/voice` (FastAPI + Pipecat). The web never talks to Vobiz or Sarvam directly.
- **Consequences:** Two deploys and a contract to keep in sync (`packages/contracts/events.schema.json`, contract tests on both sides). Each side can be built in parallel from fixtures.

## ADR-002 Pipecat with Sarvam for STT, LLM and TTS

- **Context:** Calls must handle Hindi, Telugu, English and code-mix on 8 kHz phone audio from noisy shops. Earlier drafts used ElevenLabs.
- **Decision:** Pipecat >= 1.14 pipeline with `SarvamRealtimeSTTService` (`saaras:v4`), `SarvamLLMService` (`sarvam-105b`, reasoning off) and `SarvamTTSService` (`bulbul:v4-flash`, 8 kHz). Managed agent platforms (Sarvam Voice Agents, Vapi) were rejected for the hackathon because we need custom tools, parallel orchestration, early stop and our own event stream.
- **Consequences:** One AI vendor for the voice loop, built for Indian languages and accents, and a published production guide we follow (`ARCHITECTURE.md` section 11.3). We own turn-taking tuning.

## ADR-003 Twilio now, provider interface for an Indian-number provider later (superseded by ADR-018)

- **Context:** Twilio has the best docs and the Sarvam guide we follow. Twilio's India guidelines allow outbound calls to India only from international numbers, and warn that many short calls can trigger carrier blocks. TRAI's 2026 rules require software-dialled calls to be declared.
- **Decision:** Use Twilio with an international number for the hackathon, calling only consenting volunteers. Hide it behind `TelephonyProvider` (`place_call`, `cancel_call`, `complete_call`, `validate_webhook`).
- **Consequences:** Caller ID looks foreign, acceptable for volunteers. Moving to Exotel, Vobiz or Plivo (Pipecat has serializers; Sarvam has guides) touches only `app/telephony/` and the media endpoint.

## ADR-004 The event log is the source of truth for the UI

- **Context:** We need live calls, a demo that works with no phone lines, page refresh resilience and shareable replays.
- **Decision:** Every change becomes an event with a per-hunt `seq`, persisted, then published. The UI is a pure reducer over events. Demo mode feeds scripted signals into the real orchestrator. Replays re-emit stored events.
- **Consequences:** One UI code path for demo, live, hybrid and replay. Resume is trivial (`Last-Event-ID`). Demo mode doubles as an end-to-end test of the orchestrator.

## ADR-005 SSE for the browser, WebSocket only for telephony media

- **Context:** The browser only receives updates; phone audio is bidirectional.
- **Decision:** Server-Sent Events for `GET /api/hunts/{id}/events`; WebSocket for `/vobiz/media`. Commands (create, cancel) are plain REST.
- **Consequences:** Native browser reconnect and `Last-Event-ID`, works through most proxies, no socket library on the web. Token goes in the query string because EventSource cannot set headers.

## ADR-006 Single-writer orchestrator per hunt, single service instance

- **Context:** Two shops can confirm within the same second; early stop must not double-fire.
- **Decision:** One `HuntOrchestrator` asyncio task per hunt is the only writer of that hunt's state. Workers send signals over a queue. DB writes use unique constraints as a backstop. Run exactly one voice-service instance.
- **Consequences:** No locks, no races, simple reasoning. Horizontal scale later needs routing hunts to their owning instance.

## ADR-007 Reflection before green

- **Context:** A wrong "yes" sends a worried family to the wrong shop. LLM extraction from noisy speech can be wrong.
- **Decision:** A call is `confirmed` only after an explicit shop "yes" to a read-back, deterministic checks and an independent verifier (`VERIFIER_PROVIDER` = `sarvam` or `gemini`). Anything uncertain becomes `needs_check`.
- **Consequences:** Some true positives show amber; we accept that. Zero false greens is a release gate (AC-05).

## ADR-008 Demo mode by default; live needs four keys

- **Context:** The app must be safe to open on any laptop and must never surprise anyone with a call or a bill.
- **Decision:** `APP_MODE=demo` by default. A live call needs `APP_MODE=live`, `LIVE_DIAL_ENABLED=true`, an allowlisted consented number, and in the UI the live access code plus a hold-to-confirm.
- **Consequences:** A few extra steps before live demos; `docs/DEMO_SCRIPT.md` has the checklist.

## ADR-009 SQLite locally, Postgres when deployed

- **Decision:** SQLAlchemy 2.0 async with Alembic. `sqlite+aiosqlite` by default, Supabase Postgres (Mumbai) via `postgresql+asyncpg` for deployments.
- **Consequences:** Zero-setup local dev. Avoid database-specific SQL; use conditional updates instead of `SELECT ... FOR UPDATE`.

## ADR-010 No user accounts in v1

- **Decision:** Each hunt has an unguessable `view_token` (stored hashed) and a separate `share_id` for redacted replays.
- **Consequences:** Nothing to sign up for during a demo. Losing the token means losing access to that hunt; acceptable.

## ADR-011 Motion is the only animation library in the app

- **Context:** The resource list includes Motion, GSAP, Lenis, Barba.js, React Bits, Skiper UI and others.
- **Decision:** `motion` (import from `motion/react`) for all app animation. Lenis only on the landing page, disabled for reduced motion. GSAP rejected (overlaps Motion, extra weight). Barba.js rejected (conflicts with Next.js routing). Copy-paste component sites are allowed only when the component needs no new runtime dependency besides `motion` and is restyled to our tokens.
- **Consequences:** One mental model, smaller bundle, consistent easing.

## ADR-012 Demo set in Hyderabad

- **Context:** Round 1 text used "Gaya ke paas" as an example, but the pilot city is Hyderabad and a demo shop answers in Telugu.
- **Decision:** Demo shops are in Ameerpet, Hyderabad.
- **Consequences:** Story and data agree. Only `data/shops.demo.json` and scenario files carry the location.

## ADR-013 Controlled medicines are out of scope

- **Decision:** Refuse hunts for medicines flagged `restricted` (narcotic and psychotropic substances under NDPS; examples in `data/medicines.seed.json`, verify against current schedules).
- **Consequences:** Protects against misuse and keeps SMS content within provider policy. Some legitimate needs (cancer pain) are not served in v1; documented as future work through hospital pharmacies.

## ADR-014 App audio policy and transcript retention

- **Decision:** Sau Phone stores no audio. [Hosted Sarvam records connected calls by default](https://docs.sarvam.ai/voice-agents/monitor/call-recordings). Confirm that setting before live use. Finished live hunts are eligible for cleanup in memory after 24 hours.
- **Consequences:** Less evidence for disputes; better privacy. Verification must happen at call end.

## ADR-015 Playbooks make the engine reusable

- **Context:** Round 2 gives everyone one problem statement on 27 Nov with two days to build.
- **Decision:** Use-case specifics live in `playbooks/<id>/` (request fields, call goal, prompts, fixed lines, tools, success rule, UI labels). The engine reads them.
- **Consequences:** A new phone-calling use case is mostly a new folder plus a demo scenario (`/adapt-playbook` skill).

## ADR-016 Fixed lines for disclosure and closing

- **Decision:** Disclosure greeting, early-stop courtesy line, robot answer and goodbye come from `lines.yaml`, spoken with `TTSSpeakFrame` (or pre-synthesized audio if latency demands).
- **Consequences:** Guaranteed wording for safety-critical sentences, faster first audio, easier native-speaker review.

## ADR-017 Browser plays the result in demo mode; phone callback only live

- **Decision:** In demo mode the result is spoken in the browser via `/api/tts`. The phone callback (FR-RE-3) runs only in live mode to an allowlisted number.
- **Consequences:** No accidental calls during demos; the stage demo still "speaks" the result.

## ADR-018 Vobiz replaces Twilio for phone calls

- **Context:** Twilio's free trial blocks `<Stream>` and only runs Twilio's sample call templates, so the Pipecat agent cannot run on it, and the team will not pay for an upgrade. Twilio can also call India only from a foreign number.
- **Decision:** Use Vobiz, an Indian provider: Make Call REST API, `<Stream bidirectional="true">` audio over WebSocket, the official `pipecat-vobiz` serializer, and a +91 caller ID over domestic routes. Trial: outbound only, ₹25 credit, small concurrency, KYC with Aadhaar and PAN.
- **Consequences:** The Pipecat and Sarvam pipeline is unchanged; only `app/telephony/vobiz_provider.py`, the `/vobiz/*` endpoints and env vars differ from the Twilio plan. An Indian caller ID makes calls to chemists more realistic. Trial concurrency limits live demos to a few real phones (hybrid hunts fill the rest). If KYC or the trial blocks live calls, demos fall back to in-browser calls with Pipecat's SmallWebRTC transport, labelled as such.

## ADR-019 A keyless web page served by the voice service, in front of the Next.js app

- **Context:** Round 2 (submit by 30 Nov 2026) is judged on a public repository that starts with one command and no secret keys, a three-minute video, and a deck. Nothing was running end to end: the repository had the Vobiz provider and the dial guard but no hunt engine, no web page and no Docker setup. Next.js needs Node, pnpm and a build, which adds failure modes to the one-command gate.
- **Decision:** Build the hunt engine (`app/core/hunt.py`, `orchestrator.py`, rule-based verification) and a no-build web page (`app/static/`: plain HTML, CSS and ES modules, no CDN) inside the voice service, and ship one container (`Dockerfile`, `docker-compose.yml`). The page talks to the same `/api` and SSE contract the Next.js app will use, with the state logic in a pure reducer (`reducer.js`) that Node tests replay against the recorded event log. Voice in and out uses the browser (`SpeechRecognition`, `speechSynthesis`); typing and Wispr Flow dictation always work. `/api/intake/parse` is a rule-based parser driven by a lexicon in the playbook (ADR-015), so intake needs no model key.
- **Consequences:** `docker compose up --build` is the whole product in demo mode: no keys, no database server, no phone line. The demo replays two recorded searches (Cisplatin found, rabies immunoglobulin not found) through the real engine, and the page says so (INV-8). Other medicines parse correctly but cannot start a demo hunt. Live calling still needs the Sarvam and Vobiz path (M1.2) and is off in the image. The Next.js app in `ARCHITECTURE.md` remains the target for the full product; until it exists this page is the interface, and `DESIGN_SYSTEM.md` tokens are not applied to it.

## ADR-020 nearby-live: call real pharmacies near the user, consent first on every call

- **Context:** For the finale (13 Dec 2026) the hunt has to reach real chemists near whoever is on stage, not only our own allowlisted phone. Those shops never signed up, so the INV-1 allowlist cannot be the consent record. Holds put a stranger's stock aside for someone who may not come.
- **Decision:** A third mode, `LIVE_NEARBY=true` (with `APP_MODE=live` and `LIVE_DIAL_ENABLED=true`), taking precedence over `LIVE_SHOP_ID`. The location comes from browser geolocation (only on a button click) or the area the user names, geocoded with Places Text Search (Nominatim without a key); the city, state, STD code and call language are derived from it, never hardcoded. `app/services/shop_finder.py` finds pharmacies (Places Nearby Search, Overpass fallback), normalises numbers to E.164, drops toll-free numbers, landlines from another STD area and chain call centres, ranks open now, independents, then distance, and caches for 24 h. Every call starts with a fixed, uninterruptible consent line; `ConsentGate` and `ConsentFilter` keep the shop's words away from the LLM until a clear yes, and end the call as `declined` (do-not-call list), `no_consent` or `automated_line`. `can_dial_nearby` replaces the allowlist check with the do-not-call list and persistent limits (1 call per number per day, call window, 8 concurrent, `NEARBY_MAX_HUNTS_PER_DAY`), stored in `NEARBY_STATE_DIR`. With `ALLOW_HOLDS=false` (default) the agent never asks for a hold; a call is `available` only with a price and a shop yes to a read-back whose numbers match the record (`app/core/transcript_evidence.py`, then the unchanged `verify_rules`), and the first `available` that reports at least the requested quantity stops the other calls (a shop with fewer is a partial lead: the hunt goes on, and the tile and summary say "1 of 2 reported available"; no stated number counts as one).
- **Consequences:** Demo and hybrid outputs are unchanged (`tests/unit/test_modes_unchanged.py`). The family gets the shop's public number and calls to reserve, so no stranger holds stock on our word. Shop numbers appear on live tiles (`Shop.contact_phone`) but never in shared replays or logs. TRAI's 2026 rules on software-initiated calls still apply beyond a supervised demo (SECURITY.md section 5).

## ADR-021 Sarvam Voice Agents as a second call backend

- **Context:** Our own Pipecat agent over Vobiz (ADR-020) gives live captions, but the hosted Sarvam Voice Agent "Sau Phone shop caller" handles Indian-language turn-taking on real calls with less tuning. We want to switch between them per run without touching demo or hybrid behaviour.
- **Decision:** `CALL_BACKEND=vobiz|sarvam` (default `vobiz`). With `sarvam`, `app/workers/sarvam.py` (`SarvamCallWorker`) replaces `LiveCallWorker` for the real tiles in hybrid and nearby-live; `make_call_worker` picks one. The dial guard runs unchanged before every call. `app/telephony/sarvam_va_provider.py` is the only file that calls the Sarvam outbounds endpoint (a test greps for it). Results arrive by `POST /sarvam/webhook`, verified by our own HMAC in `webhook_config.metadata` because Sarvam does not sign webhooks, and processed once per `attempt_id`. The record comes from the agent's output variables and goes through the unchanged `decide()` and `transcript_evidence`; a paraphrased read-back is aligned to the last agent turn that says both numbers, never invented (docs/SARVAM_AGENT.md).
- **Consequences:** No live captions: tiles show Dialing, Talking with an estimated timer, then the whole transcript at the end, and the page says so. Sarvam has no end-call API, so early stop only closes ringing tiles and prevents new calls; connected calls finish on their own and still update the do-not-call list. INV-2 depends on the agent's configured opening line, which must match `lines.yaml`. English "so" no longer starts a number in `parse_numbers` ("So 2 vials ..."), while Hinglish "do so" stays 200.
- **Addendum (5 Dec 2026, after the first real nearby run called Ameerpet from Tirupati):** nearby-live dials only a shop list the user confirmed (`plan_id` from `POST /api/nearby/locate`, one use, 15 minutes), the user's own location wins over an area named in the request and a different place makes the page ask first, and the samples and placeholders name no real place.
