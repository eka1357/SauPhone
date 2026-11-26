# IMPLEMENTATION_PLAN.md

Prioritized, risk-first roadmap from an empty repo (26 Nov 2026) to the finale (13 Dec 2026). Work one milestone at a time, tasks in order. Every task names its owner, output and how it is verified.

**Roles (team of two):** **A = Voice lead** (`apps/voice`, telephony, prompts). **B = Web lead** (`apps/web`, design system, e2e). Both own docs, demo and pitch. The two meet at the contract (`packages/contracts/events.schema.json`), so they can work in parallel from hour one.

---

## 0. How to run this plan with Antigravity (Gemini Flash)

1. Give the agent one milestone task group at a time using the **Agent prompt** under each milestone. Ask it to write a plan first and approve it before it edits files.
2. Keep tasks small (an hour or two each). Small tasks keep a fast model from drifting.
3. When the agent is unsure about an external API (Pipecat, Sarvam, Vobiz), it must open the official docs (`ARCHITECTURE.md` section 17) and record what it used in `docs/SPIKE_NOTES.md`. Do not accept guessed parameter names.
4. End every milestone with `/verify-milestone M<n>` and fix everything it reports.
5. Commit after every green task (Conventional Commits). Push at least twice a day.
6. Dictate prompts with Wispr Flow; it is faster and it is the sponsor's tool (mention it in the video).

## 1. Timeline

| Date (2026) | Milestone | Owner | Outcome |
|---|---|---|---|
| **Thu 26 Nov** | Submit Round 1 (Idea, Prompt, Impact texts are ready); M0 Foundations; M1 Voice spike starts; M2 starts | both; A; B | Repo running locally; first real AI call to a team phone |
| **Fri 27 Nov** | Round 2 statement arrives: run section 4 protocol (2 h); finish M2; start M3 | both | Demo hunt works end to end in the browser |
| **Sat 28 Nov** | M3 Live engine; M4 Intake; M5 Verification and results | A; B; both | Live hunt with 3 phones and early stop; voice intake |
| **Sun 29 Nov** | M6 Round 2 adaptation, deploy, video, submit (target 6 h before the deadline) | both | Submitted |
| Mon 30 Nov to Tue 1 Dec | Buffer, bug fixes, rest, start M7 | both | |
| **Wed 2 Dec** | Shortlist announced | | |
| Thu 3 to Wed 9 Dec | M7 Finale hardening | both | Polished, accessible, fast, shareable |
| Sun 6 to Sat 12 Dec | M8 Consent-based pilot calls, pitch, rehearsals | both | Real numbers for the pitch; 10 rehearsals |
| **Sun 13 Dec** | Finale | both | |

## 2. Why this order (critical path and top risks)

1. **R1 Phone audio, latency, STT accuracy** decide whether the product works at all, so the voice spike (M1) runs on day one.
2. **R3 Unknown Round 2 statement:** build the generic engine and demo mode before Sau-Phone-only polish.
3. **R6 Stage reliability:** demo mode (M2) gives a working product even if telephony fails; it is built in parallel with M1.
4. **R2 Accounts:** Vobiz account, KYC and trial number are done on day one (M0.9). Twilio was dropped (ADR-018).
5. Everything else (landing, share, SMS, Telugu UI) is after the shortlist.

Full risk register: section 7.

## 3. Milestones

### M0 Foundations (26 Nov, about 3 h, both)

| ID | Task | Owner | Done when |
|---|---|---|---|
| M0.1 | `git init`, add this documentation pack at the repo root, first commit, push to a private GitHub repo | A | repo on GitHub |
| M0.2 | Root workspace: `package.json` with scripts `dev`, `dev:web`, `dev:voice`, `check`, `e2e`, `simulate`, `db:migrate`, `seed` (names from `AGENTS.md` section 4); `pnpm-workspace.yaml`; `.nvmrc` (Node LTS, 24 or newer); `concurrently` for `dev` | B | `pnpm dev` starts both apps |
| M0.3 | Scaffold `apps/web`: Next.js 16 (App Router, TypeScript strict, Tailwind v4, ESLint, `src/`), install `motion`, `lucide-react`, `zod`; `shadcn init` and add `button`, `sheet`, `dialog`, `sonner`, `tooltip`; tokens and fonts from `DESIGN_SYSTEM.md` section 15; `<MotionConfig reducedMotion="user">`; theme toggle; `next.config.ts` loads the repo-root `.env` with `@next/env` | B | home page renders with tokens in light and dark |
| M0.4 | Scaffold `apps/voice` with uv (Python 3.12): FastAPI app factory, `settings.py` reading the repo-root `.env`, `/healthz`, `/readyz`, `/api/config`; ruff, mypy, pytest, pytest-asyncio config; `Dockerfile` | A | `curl :8000/api/config` returns demo mode |
| M0.5 | DB: SQLAlchemy models from `ARCHITECTURE.md` section 6, first Alembic migration, `app/tools/seed.py` loading `data/shops.demo.json` and `data/medicines.seed.json` | A | `pnpm db:migrate && pnpm seed` works on SQLite |
| M0.6 | Contracts: pydantic event models (`app/events/models.py`) and zod schemas (`src/lib/contracts.ts`) mirroring `events.schema.json`; contract tests validating `packages/contracts/fixtures/events.examples.json` on both sides | A + B | tests green on both sides |
| M0.7 | Playbook loader with startup validation (`app/playbooks/loader.py`), regex placeholder renderer that fails on missing keys | A | loader test loads `medicine_hunt` and rejects a broken copy |
| M0.8 | CI: GitHub Actions running `pnpm check` on push | B | green badge |
| M0.9 | **Human tasks (Eka):** Sarvam key; Vobiz Auth ID, Auth Token and trial number in `.env` (done), KYC, concurrency checked; ngrok or cloudflared; collect 3 volunteer phones with written consent into `data/allowlist.csv` (`docs/SETUP_ACCOUNTS.md`) | human | keys in `.env`, allowlist has 3 rows |

**Acceptance:** `pnpm dev` serves `localhost:3000` and `localhost:8000/healthz`; `pnpm check` passes; `/api/config` shows `mode: demo`; contract tests pass on both sides.

**Agent prompt (M0):**
> Read AGENTS.md, ARCHITECTURE.md sections 3, 4, 6 and 14, DESIGN_SYSTEM.md section 15, and IMPLEMENTATION_PLAN.md M0. Do tasks M0.2 to M0.8 in order, one at a time, using exactly the folder layout, script names and env var names in these docs. Check current CLI flags with `--help` before scaffolding. Do not build any feature beyond M0. After each task, run its check and show me the output, then wait for my OK. Finish with /verify-milestone M0.

### M1 Voice spike: one real call (26 Nov, about 5 h, A)

Goal: prove phone-quality Hindi conversation with Sarvam through Pipecat, and pin down the exact Pipecat APIs we will use.

| ID | Task | Done when |
|---|---|---|
| M1.1 | `app/telephony/vobiz_provider.py` minimal `place_call` (Make Call with `answer_url`, `ring_url`, `hangup_url`, `hangup_on_ring`, `time_limit`); `POST /vobiz/answer` returning the bidirectional `<Stream>` XML; `WS /vobiz/media` with `parse_vobiz_start`, `VobizFrameSerializer` and the HMAC check; `app/tools/dial_test.py --shop vol-01` that refuses anything not in the allowlist and asks for typed confirmation | a team phone rings from the +91 Vobiz number |
| M1.2 | Pipecat pipeline per `ARCHITECTURE.md` section 11.3 (realtime STT `saaras:v4` hi-IN, sarvam-105b with `reasoning_effort="none"`, Bulbul v4 Flash at 8 kHz, external turn strategies, no Pipecat VAD); greeting from `lines.yaml` via `TTSSpeakFrame` after the 1.5 s hello wait; `call_prompt.md` rendered with a test request; tools registered but only logging | a 60 s conversation completes |
| M1.3 | Measure with `MetricsLogObserver`: first audio after hello, reply latency p50 and p95 over 10 turns, STT accuracy on 10 scripted utterances including "chaar sau bees", "dhai sau", "haan ji" | numbers recorded |
| M1.4 | Try barge-in with "haan" and "achha" while the agent talks; try "ruko" and 20 s silence; try Telugu and English calls; try switching language mid-call (STT settings update live; check TTS) | behaviors recorded |
| M1.5 | Write `docs/SPIKE_NOTES.md`: Pipecat version, exact imports and APIs used (function calling, speak frame, end of pipeline, settings update, Vobiz hang-up endpoint, callback signature check), Sarvam voices chosen for hi, te, en, latency table, problems, decisions | file complete and reviewed |

**Acceptance:** AC-07 (p50 reply latency <= 1.2 s on a real call) or a written plan to get there; AC-04 disclosure line is the first audio.

**Agent prompt (M1):**
> Read AGENTS.md, ARCHITECTURE.md section 11, docs/CONVERSATION_DESIGN.md sections 1 to 5, SECURITY.md section 4, and IMPLEMENTATION_PLAN.md M1. Build tasks M1.1 and M1.2 only. Follow the Sarvam Pipecat production guide values exactly (linked in ARCHITECTURE.md section 17); when a Pipecat API is unclear, read the current Pipecat docs or source and write down what you used in docs/SPIKE_NOTES.md. Dial only numbers in data/allowlist.csv through dial_guard, and stop to ask me before the first real call. Then help me run M1.3 to M1.5.

### M2 Demo hunt end to end (26 to 27 Nov, A and B in parallel)

**A (voice service):**

| ID | Task | Done when |
|---|---|---|
| M2.A1 | `app/core/states.py`: enums and transition tables for hunt and call (`ARCHITECTURE.md` section 7) | table tests pass, illegal transitions raise |
| M2.A2 | `app/events/`: store with per-hunt `seq`, bounded bus, SSE endpoint with snapshot, `Last-Event-ID` resume, ping | resume test passes |
| M2.A3 | `HuntOrchestrator` (single writer, `CallSignal` queue, early stop, terminal evaluation, summary, spoken result via `lines.yaml`), registry, watchdog | unit tests with fake workers |
| M2.A4 | `core/numbers.py` and `core/verify_rules.py` (deterministic checks, decision table); `DemoCallWorker` playing `data/demo/*.json` with `on_stop` and `DEMO_SPEED`; demo verifier returns the scenario's canned output | golden `number` and `affirmation` cases pass |
| M2.A5 | Hunts API: create (demo), snapshot, events, cancel; `Idempotency-Key`; rate limits | API tests |
| M2.A6 | Contract test: run both scenarios at `DEMO_SPEED=20`, validate every event against the schema, assert each scenario's `expected` block | test green |

**B (web):**

| ID | Task | Done when |
|---|---|---|
| M2.B1 | `lib/status.ts` (status map from `DESIGN_SYSTEM.md` section 3.1), `lib/motion.ts`; dev page `/dev/states` rendering every tile status in light and dark | visual check at 360 and 1280 px |
| M2.B2 | Components: StatusPill, CallTile (full and compact), CaptionLine (with `lang`), HuntHeader, ModeBadge, RadarField, LiveAnnouncer, StatusLegend | unit tests with RTL |
| M2.B3 | `hunt-reducer.ts` (pure, idempotent on `seq`) with tests from fixtures; `use-hunt-stream.ts` (EventSource, resume, backoff) | reducer tests |
| M2.B4 | Hunt page wired to SSE; basic ResultSheet; exhausted summary card | demo runs in the browser |
| M2.B5 | `/app` minimal: scenario picker and "Use example" (scenario `sample_utterance`) creating a demo hunt | navigation works |
| M2.B6 | Playwright: AC-01, AC-02, AC-09, AC-11 and axe on the hunt page, at 360x800 and 1280x800 | e2e green |

**Acceptance:** AC-01, AC-02, AC-09, AC-11; axe clean on the hunt page.

**Agent prompt (M2, voice):**
> Read AGENTS.md, ARCHITECTURE.md sections 2, 5, 7, 8 and 10, docs/API_CONTRACT.md, packages/contracts/events.schema.json, data/demo/*.json and IMPLEMENTATION_PLAN.md M2. Implement M2.A1 to M2.A6 in order with tests first for core logic. The orchestrator is the only writer of hunt state. Demo mode must run through the same orchestrator, verify rules and events as live mode. Stop after each task and show test output.

**Agent prompt (M2, web):**
> Read AGENTS.md, DESIGN_SYSTEM.md (all), docs/API_CONTRACT.md sections 3 and 4, packages/contracts/fixtures/events.examples.json and IMPLEMENTATION_PLAN.md M2. Implement M2.B1 to M2.B6 in order. Use only tokens and motion presets from the design system, icon plus label for every status, reduced-motion paths, and keyboard access. Check each screen in the browser at 360 px and 1280 px in light and dark, then run the e2e tests.

### M3 Live hunt engine (27 to 28 Nov, A)

| ID | Task | Done when |
|---|---|---|
| M3.1 | Full `TelephonyProvider` for Vobiz: place, cancel, complete, validate webhook; retries with backoff and jitter; circuit breaker | unit tests with a fake client |
| M3.2 | `core/dial_guard.py` and allowlist loader (FR-OP-2), `do_not_call` check, call window, daily and per-shop caps, both live flags | AC-03 table tests and the grep test |
| M3.3 | `LiveCallWorker`: spike pipeline plus `CaptionTap`, tool handlers (`record_answer` to signal, `wait_on_line`, `switch_language`, `end_call` with `end_call_lines`), idle re-prompt paused in line wait, wrap-up at 80 s, stop signal speaks `early_stop` | a single live call produces correct events |
| M3.4 | `POST /vobiz/ring` and `/vobiz/hangup` (signature, dedupe on CallUUID and Event) mapping to call statuses; `/vobiz/answer` and media WS bootstrap | callback tests |
| M3.5 | Kill switch (`POST /api/admin/kill`), watchdog, Vobiz `time_limit` | AC-12 |
| M3.6 | Simulator (`pnpm simulate`): text-mode agent loop with the same prompt and tools against the 12 personas in `docs/CONVERSATION_DESIGN.md` section 10 | AC-06 |
| M3.7 | Live test LT-2 (3 volunteer phones, early stop) from `docs/TESTING.md` section 11; add metrics to `docs/SPIKE_NOTES.md` | AC-08 |

**Agent prompt (M3):**
> Read AGENTS.md, SECURITY.md sections 3 and 4, ARCHITECTURE.md sections 11 and 12, docs/CONVERSATION_DESIGN.md, docs/SPIKE_NOTES.md and IMPLEMENTATION_PLAN.md M3. Implement M3.1 to M3.6 in order. The Vobiz Make Call request may appear only in vobiz_provider.py and only after dial_guard allows it; add the test that proves it. Reuse the exact Pipecat APIs recorded in SPIKE_NOTES.md. Run the simulator after any prompt or tool change. Ask me before any real call.

### M4 Voice intake and read-back (27 to 28 Nov, A for APIs, B for UI)

| ID | Task | Owner | Done when |
|---|---|---|---|
| M4.A1 | `services/sarvam.py`: STT REST (`saaras:v4`, language unknown), chat with the `set_request` tool and reasoning off, TTS REST (24 kHz for browser, 8 kHz for phone), translate; timeouts, retries, breakers, TTS disk cache | A | unit tests with respx |
| M4.A2 | `/api/intake/transcribe`, `/api/intake/parse` (catalog match, ambiguous aliases, restricted refusal, needed-by normalization from `playbook.yaml`, read-back from `lines.yaml`), `/api/tts` | A | golden `intake` cases pass (`-m golden`) |
| M4.B1 | `lib/audio/recorder.ts` (mic to 16 kHz mono WAV, 30 s cap, 2.5 s silence auto-stop) and MicButton with all states and the permission primer | B | works in Chrome Android and Safari iOS |
| M4.B2 | FlowTextInput, RequestChips (edit), ClarifyChoice, ReadbackBar (plays TTS), live access code dialog, HoldToConfirm with dialog alternative | B | keyboard path works |
| M4.B3 | Demo rule: if the parsed medicine differs from the chosen scenario's medicine, show "Demo shops only know about {medicine}; using the demo request" and use the scenario request | B | e2e |
| M4.B4 | e2e: text path (as Wispr Flow would type) to confirm to demo hunt; mic path with Chromium fake audio capture from a WAV fixture | B | e2e green; AC-13 |

**Agent prompt (M4):**
> Read AGENTS.md, docs/CONVERSATION_DESIGN.md section 8, docs/API_CONTRACT.md section 3 (intake), DESIGN_SYSTEM.md sections 10 to 13, playbooks/medicine_hunt/intake_prompt.md, lines.yaml and IMPLEMENTATION_PLAN.md M4. Implement the tasks for your side in order. Never translate medicine names. Every voice step must also work by text and keyboard.

### M5 Verification and results (28 Nov, both)

| ID | Task | Owner | Done when |
|---|---|---|---|
| M5.1 | `voice/verifier.py` with `sarvam` and `gemini` providers, 8 s budget, exact-substring evidence check, decision integration and reasons | A | golden `shop_reply` eval meets AC-05 |
| M5.2 | ResultSheet complete: Directions, Call shop (live only), Share (Web Share API with copy fallback), spoken result, backup holds, `available` leads, needs-check list with "Call them yourself" | B | e2e |
| M5.3 | Write `stock_observations` for every finished call | A | DB test |
| M5.4 | English gloss for live captions behind `ENABLE_CAPTION_TRANSLATION` | A | live test |

### M6 Round 2, deploy, submit (28 to 29 Nov, both)

| ID | Task | Done when |
|---|---|---|
| M6.1 | Run the Round 2 protocol (section 4); if it fits, create the new playbook with `/adapt-playbook` | decision written in `docs/DECISIONS.md` |
| M6.2 | Deploy: web on Vercel, voice service as one Docker instance near India, Supabase Postgres (Mumbai), env vars, CORS, `PUBLIC_BASE_URL`, health checks (`docs/SETUP_ACCOUNTS.md`) | demo hunt works on a phone over 4G |
| M6.3 | Minimal landing (FR-LA-1) with "Try the demo"; basic privacy page | live URL |
| M6.4 | Record the video (`docs/DEMO_SCRIPT.md` section 2); README screenshots | video under the time limit |
| M6.5 | Submission checklist (`docs/LAUNCH_CHECKLIST.md` part B); submit early | confirmation received |

### M7 Finale hardening (3 to 9 Dec, both)

- Full landing page meeting all 20 items of `docs/LAUNCH_CHECKLIST.md` part A (AC-14).
- Replay links `/r/<share_id>` (FR-SH-1); record a rehearsal hunt as the stage fallback.
- Hybrid hunts with labelled SIM tiles (FR-HU-9); callback call (FR-RE-3); SMS behind the flag (FR-RE-4); next batch (FR-HU-10).
- Hindi and Telugu UI strings with native review; voice confirm and edit (FR-IN-8, FR-IN-9).
- Metrics endpoint and cost estimate per hunt (FR-OP-5).
- Accessibility audit (AC-10), performance budget (NFR-7), error and empty states for every screen.
- Load check: 3 concurrent demo hunts plus 1 live hunt on the deployed service without event lag over 500 ms.

### M8 Pilot, pitch, rehearsal (6 to 12 Dec, both)

- Consent visits: ask chemists in person if they agree to one AI test call; record consent in the allowlist; up to 30 calls, supervised, inside the call window (`SECURITY.md` section 5). Report answer rate, clear-answer rate, median call length as they are.
- Pitch deck and a 3-minute story (`docs/DEMO_SCRIPT.md` section 3).
- Ten full rehearsals with the fallback ladder; time every run.
- Stage kit (`/stage-rehearsal`).

## 4. Round 2 protocol (27 Nov, first 2 hours after the statement)

1. Both read the statement twice. Write it into `docs/ROUND2.md` verbatim with the submission format and deadline.
2. Classify the fit:
   - **A, direct:** the problem needs reaching many people or businesses by phone, or a voice agent in Indian languages. Build a new playbook on the engine.
   - **B, partial:** voice-first intake, read-back and multilingual speech matter, but not outbound calls. Reuse intake, TTS, read-back, the event UI and the design system; replace the hunt with the new flow.
   - **C, none:** reuse the stack, design system and deployment only.
3. Write the one-paragraph brief (who, what, success, must never happen) and a 6-step demo story before any code.
4. Decide the cut list for the Round 2 build (section 5) and update section 1 dates.
5. Record the decision as a new ADR in `docs/DECISIONS.md`.

## 5. Cut list (drop from the top when behind; never drop the "keep" column)

| Drop first | Then | Keep no matter what |
|---|---|---|
| SMS, callback call, connect to shop | Telugu UI, voice confirm | Dial guard and allowlist |
| Full landing animations, Lenis | Caption translation | AI disclosure line |
| Replay share links | LLM verifier (keep deterministic rules) | Read-back before green |
| Admin metrics page | Live words while speaking | Demo mode |
| Next batch, referrals as new calls | Hybrid hunts | Early stop |
| Stock observation hints | Missed-call intake (already P2) | Basic accessibility, reduced motion |

## 6. Definition of done for a milestone

`/verify-milestone M<n>` passes: `pnpm check` green, milestone acceptance criteria shown with evidence, e2e green when UI changed, docs and `.env.example` updated, no console errors in the demo flow, a short entry in `docs/SPIKE_NOTES.md` for any live test.

## 7. Risk register

| ID | Risk | Likelihood | Impact | Mitigation | Trigger to act |
|---|---|---|---|---|---|
| R1 | Reply latency or STT accuracy poor on phone audio | medium | high | Spike first; explicit language; VAD tuning; reasoning off; short prompts; pre-synthesized lines | p50 > 1.5 s after tuning |
| R2 | Vobiz KYC delay or trial limits (concurrency, ₹25 credit) | medium | high | KYC on day one; short calls; hybrid hunts; in-browser call fallback (SmallWebRTC); demo mode | no successful call by 27 Nov night |
| R3 | Round 2 statement does not fit | medium | high | Generic engine, playbooks, protocol in section 4 | statement read |
| R4 | Agent writes outdated Pipecat code | high | medium | Pin version; SPIKE_NOTES as the source; tests | API errors at runtime |
| R5 | 8 parallel calls unstable | medium | medium | Test 3 then 8; `MAX_CONCURRENT_CALLS`; hybrid hunt with SIM tiles | dropped audio or lag |
| R6 | Venue network fails | medium | high | Hotspot; local voice service; pre-warmed TTS cache; replay fallback | ping loss on site |
| R7 | Chemists hang up on an AI caller | high | medium | Measure honestly in M8; shorter greeting; same engine for donor or hospital calling | answer rate < 30% |
| R8 | Regulatory exposure (TRAI) | low with consent | high | Consent-only calls, low volume, disclosure, declared caller before scale | any call beyond volunteers |
| R9 | Costs overrun | low | medium | Daily caps, demo default, small prepaid Vobiz balance | balance drops fast |
| R10 | Two-person bandwidth | high | medium | Cut list; parallel tracks; no gold-plating before 2 Dec | behind schedule by 4 h |
