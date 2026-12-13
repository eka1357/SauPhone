# ARCHITECTURE.md: Sau Phone

How the system is built. Product intent lives in `PRODUCT.md`; the wire contract in `docs/API_CONTRACT.md` and `packages/contracts/events.schema.json`; decision history in `docs/DECISIONS.md`.

---

## 1. Overview

```mermaid
flowchart LR
  subgraph Browser
    W[Next.js web app<br/>intake, hunt tiles, result]
  end
  subgraph Voice service [apps/voice: FastAPI + Pipecat, one process]
    API[REST + SSE API]
    ORC[HuntOrchestrator<br/>one per hunt]
    LW[LiveCallWorker x N]
    DW[DemoCallWorker x N]
    PIPE[Pipecat pipeline per call<br/>STT > LLM + tools > TTS]
    VER[Verifier]
    BUS[(Event bus + store)]
  end
  DB[(Postgres or SQLite)]
  TW[Vobiz Voice<br/>REST + audio stream]
  SV[Sarvam AI<br/>Saaras v4 STT, sarvam-105b, Bulbul v4]
  PH[Shop phones]

  W -- REST --> API
  W -- SSE events --> API
  API --> ORC
  ORC --> LW & DW
  LW -- Make Call / hang up --> TW
  TW <-- PSTN --> PH
  TW -- signed callbacks --> API
  TW <-- wss media 8 kHz --> PIPE
  PIPE <--> SV
  LW --- PIPE
  ORC --> VER --> SV
  ORC --> BUS --> DB
  BUS --> API
```

Two deployables:

1. **Web** (`apps/web`): Next.js on Vercel. Renders the landing page, the intake flow, the hunt view and replays. Talks only to the voice service.
2. **Voice service** (`apps/voice`): one long-running Python process. Owns hunts, dialing, Pipecat pipelines, verification, events and the database. Needs public HTTPS and WSS for Vobiz.

Everything a user sees is driven by an **append-only event log per hunt**. Live calls, demo scenarios and replays all produce the same events, so the UI has one code path (ADR-004).

## 2. Components and responsibilities

| Component | Location | Owns | Must not |
|---|---|---|---|
| Intake API | `app/api/intake.py` | transcribe (Sarvam STT REST), parse (sarvam-105b with a `set_request` tool), TTS for read-back | create hunts |
| Hunts API | `app/api/hunts.py` | create, snapshot, SSE stream, cancel | dial directly |
| HuntOrchestrator | `app/orchestrator/hunt.py` | the hunt state, the call plan, early stop, final status, all event emission for its hunt | share state with other hunts |
| Planner | `app/core/planner.py` | ordered call plan from shops, observations and limits | do I/O |
| Dial guard | `app/core/dial_guard.py` | the only yes/no on placing a real call | be bypassed |
| LiveCallWorker | `app/orchestrator/workers/live.py` | one real call: Vobiz Make Call, status tracking, hosting the Pipecat pipeline, hang-up | write to the DB |
| DemoCallWorker | `app/orchestrator/workers/demo.py` | replay one shop's scripted timeline, react to stop | touch the network |
| Pipecat pipeline | `app/voice/pipeline.py` | audio in, STT, LLM with tools, TTS, audio out, captions | decide `confirmed` |
| Verifier | `app/voice/verifier.py` + `app/core/verify_rules.py` | deterministic checks and LLM verification of each finished call | run during the call |
| Event bus and store | `app/events/` | sequence numbers, persistence, fan-out, resume | drop status events silently |
| Telephony provider | `app/telephony/` | Vobiz specifics behind a small interface | leak provider types to the orchestrator |
| Playbook loader | `app/playbooks/loader.py` | load and validate `playbooks/<id>/` | contain use-case logic in Python |
| Web hunt stream | `apps/web/src/lib/use-hunt-stream.ts` | EventSource, reconnect, pure reducer | compute business rules |

**Single writer rule:** only the HuntOrchestrator changes a hunt or its calls. Workers send `CallSignal`s to the orchestrator over an `asyncio.Queue`. This removes races (two shops saying yes in the same second) without distributed locks (ADR-006).

## 3. Tech stack

Pin exact versions in lockfiles at scaffold time (M0). Do not upgrade majors during the hackathon.

### 3.1 Web

| Package | Version line | Why |
|---|---|---|
| next | 16.4.x (Active LTS at time of writing; take the newest 16.4 patch, it includes the November 2026 security release) | App Router, SSR/SSG for landing, Metadata API for SEO |
| react, react-dom | 19.x (as required by Next 16) | |
| typescript | 5.x, `strict: true` | |
| tailwindcss + @tailwindcss/postcss | 4.x | tokens via `@theme`, fast |
| shadcn/ui (CLI copies components) | latest CLI | accessible primitives on Radix; we own the code |
| motion | 12.x, import from `motion/react` | the only animation library in the app (ADR-011) |
| lucide-react | latest | icons |
| zod | 3.x or 4.x | validate API payloads and events |
| lenis | latest, landing page only, P1 | smooth scroll on `/` only, disabled for reduced motion |
| @next/env | bundled | load the repo-root `.env` in `next.config.ts` |
| Dev: vitest, @testing-library/react, @playwright/test, @axe-core/playwright, eslint, prettier, @lhci/cli | | tests and gates |

Not used: GSAP, Barba.js, three.js, Redux, Zustand, TanStack Query (SSE + fetch cover our needs).

### 3.2 Voice service

| Package | Version line | Why |
|---|---|---|
| python | 3.12 (Pipecat needs 3.11+) | |
| uv | latest | env and lockfile, fast on Windows and macOS |
| pipecat-ai[websocket,sarvam,runner] | >= 1.14 | Sarvam realtime STT, Bulbul v4 Flash, FastAPI WebSocket transport, `PipelineWorker` API |
| fastapi + uvicorn[standard] | latest | REST, WebSocket for Vobiz audio |
| sse-starlette | latest | SSE with ping and disconnect handling |
| pydantic v2, pydantic-settings | | models and settings |
| sqlalchemy[asyncio] 2.x, alembic, aiosqlite, asyncpg | | DB, migrations |
| pipecat-vobiz | >= 0.1.1 (Vobiz tested it with Pipecat 1.15) | `VobizFrameSerializer` and `parse_vobiz_start` for Vobiz audio streams; Vobiz REST calls use plain httpx |
| sarvamai | latest | official SDK for REST STT, chat, TTS, translate in intake |
| httpx, tenacity | | HTTP and retries |
| python-ulid | | sortable ids |
| loguru | (Pipecat already uses it) | structured logs with a masking filter |
| pyyaml, jsonschema | | playbooks, contract tests |
| python-multipart, tzdata | | FastAPI form-encoded Vobiz callbacks; IANA timezone data for `zoneinfo` on Windows |
| google-genai | optional | Gemini verifier when `VERIFIER_PROVIDER=gemini` |
| Dev: pytest, pytest-asyncio, respx, time-machine, ruff, mypy | | |

## 4. Repository layout

```
sau-phone/
  package.json             pnpm workspace root; scripts from AGENTS.md section 4
  pnpm-workspace.yaml      apps/web, packages/contracts
  .env.example             all env vars (copy to .env at repo root; both apps read it)
  apps/
    web/
      next.config.ts       loadEnvConfig(repo root); security headers
      src/
        app/
          layout.tsx                 fonts, theme, <MotionConfig reducedMotion="user">
          page.tsx                   landing  /
          app/page.tsx               intake and confirm  /app
          app/hunt/[huntId]/page.tsx hunt view and result
          r/[shareId]/page.tsx       replay
          privacy/page.tsx  terms/page.tsx  not-found.tsx
          robots.ts  sitemap.ts  opengraph-image.tsx
        components/
          ui/          shadcn primitives (button, sheet, dialog, toast, tooltip)
          intake/      mic-button, flow-text-input, request-chips, clarify-choice, readback-bar, hold-to-confirm
          hunt/        hunt-header, call-tile, status-pill, caption-line, radar-field, result-sheet, status-legend
          landing/     hero, how-it-works, safety, faq, built-with
          common/      mode-badge, live-announcer, theme-toggle, language-switcher
        lib/
          api.ts               typed client for docs/API_CONTRACT.md
          contracts.ts         zod mirror of events.schema.json
          hunt-reducer.ts      pure reducer: events to view state (unit-tested)
          use-hunt-stream.ts   EventSource, resume, reducer wiring
          audio/recorder.ts    mic to 16 kHz mono WAV
          audio/player.ts      play read-back and result audio
          motion.ts            motion presets (DESIGN_SYSTEM.md section 9)
          format.ts            INR, times in IST, masking
        content/  en.ts  hi.ts  te.ts
        styles/globals.css     tokens (DESIGN_SYSTEM.md section 3)
      tests/      unit tests (vitest)
      e2e/        playwright specs
    voice/
      pyproject.toml  uv.lock  alembic.ini  alembic/versions/
      app/
        main.py            app factory, routers, lifespan (load playbooks, allowlist, warm TTS cache)
        settings.py        Settings (reads repo-root .env)
        api/               config, intake, hunts, share, admin, vobiz_webhooks, errors
        core/              pure logic: states, dial_guard, planner, numbers, verify_rules, readback, redact
        orchestrator/      hunt.py, registry.py, signals.py, workers/{base,live,demo}.py
        voice/             pipeline.py, tools.py, lines.py, caption_tap.py, verifier.py
        telephony/         base.py, vobiz_provider.py
        playbooks/         loader.py
        events/            models.py, bus.py, store.py, sse.py
        db/                models.py, session.py, repos.py
        services/          sarvam.py, breaker.py, ratelimit.py, jobs.py, logging.py
        tools/             simulate.py, seed.py, dial_test.py, warm_cache.py
      tests/  unit/ integration/ golden/ contract/
  packages/contracts/      events.schema.json, fixtures/
  playbooks/medicine_hunt/ playbook.yaml, intake_prompt.md, call_prompt.md, verifier_prompt.md, lines.yaml, tools.json
  data/                    demo/, shops.demo.json, medicines.seed.json, allowlist.example.csv, golden/
```

## 5. Key flows

### 5.1 Intake

```mermaid
sequenceDiagram
  participant U as User
  participant W as Web
  participant V as Voice API
  participant S as Sarvam
  U->>W: tap mic, speak (or Wispr Flow types)
  W->>V: POST /api/intake/transcribe (WAV 16 kHz)
  V->>S: STT REST saaras:v4, language unknown
  S-->>V: transcript + language
  V-->>W: {text, language, confidence}
  W->>V: POST /api/intake/parse {text, language}
  V->>S: chat sarvam-105b, tool set_request, reasoning off
  S-->>V: tool call arguments
  V->>V: catalog match, restricted check, number normalize, read-back render
  V-->>W: {request, clarify?, readback}
  W->>V: POST /api/tts {text, language}
  V-->>W: audio/wav (cached by hash)
  U->>W: Confirm (live: hold 1.2 s)
```

The parse step uses a tool call, not free JSON, so the output is structured. If the model returns invalid arguments, validate with pydantic, retry once with the error message, then fall back to a clarify question.

### 5.2 Live hunt and one call

```mermaid
sequenceDiagram
  participant W as Web
  participant V as Voice API
  participant O as Orchestrator
  participant G as Dial guard
  participant T as Vobiz
  participant P as Pipecat pipeline
  W->>V: POST /api/hunts {request, mode: live}
  V->>O: start(hunt)
  O->>O: plan calls (planner)
  loop every DIAL_INTERVAL_MS while slots free
    O->>G: can_dial(shop, now, counters)
    G-->>O: allowed or reason
    O->>T: Make Call (from, to, answer_url, ring_url, hangup_url, hangup_on_ring, time_limit)
  end
  T-->>V: POST /vobiz/ring, later /vobiz/hangup (signed callbacks)
  V->>O: CallSignal(status)
  T->>V: POST /vobiz/answer?call_id&sig (shop answered)
  V-->>T: XML Stream bidirectional to wss host /vobiz/media?call_id&sig
  T->>V: WS /vobiz/media (start event: callId, streamId, mediaFormat)
  V->>P: build pipeline for call_id (verify sig first)
  P->>P: wait up to 1.5 s for "hello", speak disclosure line
  P->>P: conversation; tools record_answer, wait_on_line, switch_language, end_call
  P-->>O: CallSignal(caption) per final utterance
  P-->>O: CallSignal(record) then pipeline ends, auto hang-up
  O->>O: verify (deterministic + verifier), decide status
  O-->>W: events over SSE
  O->>O: held >= requested? early stop others
```

### 5.3 Early stop

1. Orchestrator sets `hunt.status = found` and emits `hunt.updated` immediately.
2. For each non-terminal call: `queued` becomes `stopped` (never dialed); `ringing` gets the Vobiz hang-up request (it also cancels a call not yet answered); `talking` gets a stop signal: the pipeline speaks the courtesy line (`lines.yaml: agent.early_stop`) and ends.
3. Each call reaches `stopped` within 5 s (AC-08). Partial facts already heard (for example "only one vial") are kept in that call's `result` and sent in a `call.result` event with status `stopped` and verification decision `needs_check` (reason `stopped_early`), so the UI can show "Stopped, had 1 vial (unverified)".

### 5.4 Demo mode

`DemoCallWorker` plays `data/demo/<playbook>.<scenario>.json`. Each shop has a timeline of steps (`status`, `caption`, `line_wait`, `result`) and an `on_stop` branch. The worker emits the same `CallSignal`s a live call would, at `at_ms / DEMO_SPEED`. The orchestrator, verifier rules, early stop and events run unchanged, so demo mode is also our main integration test.

### 5.5 Replay

`GET /api/share/{share_id}` returns a redacted snapshot of the hunt's start plus the redacted event list with timestamps. The web replays events with their original relative timing (1x or 2x). Replays are always labelled "Replay of a hunt from <date>" (INV-8).

## 6. Data model

SQLAlchemy 2.0 async models in `app/db/models.py`. All timestamps UTC (`timestamptz`); display in IST. JSON columns use `sqlalchemy.JSON`.

| Table | Columns (key ones) | Notes |
|---|---|---|
| `shops` | `id` text PK, `name`, `area`, `address`, `landmark` JSON, `lat`, `lng`, `languages` JSON (first = default), `phone_e164` nullable, `is_demo` bool, `allowlisted` bool, `consent_by`, `consent_at`, `consent_note`, `do_not_call` bool, timestamps | `phone_e164` never leaves the server; `do_not_call` is set when a shop refuses or asks not to be called again |
| `medicines` | `id` slug PK, `generic_name`, `aliases` JSON, `forms` JSON, `common_strengths` JSON, `units` JSON, `confusable_with` JSON, `restricted` bool, `notes` | seeded from `data/medicines.seed.json` |
| `hunts` | `id` ULID PK, `playbook`, `mode` (`demo`, `live`), `scenario` nullable, `status`, `request` JSON, `language`, `requested_quantity`, `held_quantity`, `winner_call_id`, `callback_phone_e164` nullable, `view_token_hash`, `share_id` unique, `idempotency_key` unique nullable, `client_ip_hash`, `created_at`, `started_at`, `ended_at` | `callback_phone_e164` purged 24 h after end |
| `calls` | `id` ULID PK, `hunt_id` FK, `shop_id` FK, `seq`, `worker` (`live`, `demo`), `status`, `end_reason`, `provider_call_id` unique nullable (Vobiz call UUID), `language`, `dialed_at`, `answered_at`, `ended_at`, `duration_s`, `line_wait` bool, `result` JSON, `verification` JSON | |
| `events` | `id` bigint PK, `hunt_id` FK, `seq` int, `type`, `data` JSON, `created_at`; unique (`hunt_id`, `seq`) | append-only; `call.caption` rows deleted after `TRANSCRIPT_RETENTION_DAYS` |
| `stock_observations` | `id`, `shop_id`, `medicine_id` nullable, `medicine_query`, `in_stock`, `quantity`, `price_inr`, `hold_agreed`, `verified`, `call_id`, `observed_at` | the ledger (FR-LE-1) |
| `notifications` | `id`, `hunt_id`, `channel` (`browser`, `voice`, `sms`), `status` (`pending`, `sent`, `failed`, `skipped`), `attempts`, `last_error`, timestamps | failed rows are the dead-letter queue; retried by `jobs.py` up to 3 times |
| `idempotency_keys` | `key` PK, `scope`, `created_at` | Vobiz callback dedupe and `POST /api/hunts` idempotency; expire after 48 h |

`CallResult` (stored in `calls.result`, sent in `call.result` events):

```json
{
  "in_stock": true,
  "quantity_available": 2,
  "unit": "vial",
  "price_inr": 420,
  "price_basis": "per_unit",
  "mrp_inr": null,
  "hold_agreed": true,
  "hold_quantity": 2,
  "hold_until_text": "कल सुबह 9 बजे तक",
  "hold_until": "2026-11-27T09:00:00+05:30",
  "readback_confirmed": true,
  "alternative_shop": null,
  "substitute_offered": null,
  "restock_eta_text": null,
  "notes": null,
  "language": "hi-IN"
}
```

Every field except `readback_confirmed` and `language` may be `null` (unknown). Never fill a field the shop did not say.

## 7. State machines and invariants

Enums live in `app/core/states.py` and `apps/web/src/lib/contracts.ts`, generated from or tested against `events.schema.json`.

### 7.1 Hunt

```mermaid
stateDiagram-v2
  [*] --> dialing: POST /api/hunts
  dialing --> found: early stop, or all calls done with a hold or an available shop
  dialing --> exhausted: all calls done, nothing held or available
  dialing --> cancelled: user cancel
  dialing --> failed: no call could be placed (guard, provider down)
  found --> [*]
  exhausted --> [*]
  cancelled --> [*]
  failed --> [*]
```

- `HUNT_MAX_DURATION_S` (300 s) forces stop of remaining calls, then the normal found or exhausted evaluation.
- Terminal hunt states never change. Calls may still move to their own terminal states after the hunt is terminal (stopping takes a few seconds).

### 7.2 Call

| From | Event | To |
|---|---|---|
| `queued` | dial placed | `ringing` |
| `queued` | stop before dial | `stopped` |
| `queued` | guard refused or create failed | `failed` |
| `ringing` | media stream started (answered) | `talking` |
| `ringing` | Vobiz hangup callback before answer (no answer, busy, rejected) or ring timeout (`hangup_on_ring`) | `no_answer` (end_reason `no_answer`, `busy`, `rejected`) |
| `ringing` | stop | `stopped` |
| `talking` | call ended and decision made (section 8) | `confirmed`, `available`, `no_stock`, `needs_check` |
| `talking` | stop (early stop, cancel, kill) | `stopped` |
| `talking` | no shop speech at all, voicemail, or the shop refused or hung up before any stock answer | `no_answer` (end_reason `silent`, `voicemail`, `rejected` or `hung_up`) |
| `talking` | wrong number | `failed` (end_reason `wrong_number`) |
| `talking` | pipeline or provider error | `failed` (end_reason `error`) |

Terminal: `confirmed`, `available`, `no_stock`, `no_answer`, `no_result`, `needs_check`, `stopped`, `failed`. Only `no_result` may be replaced by a signed hosted result while the hunt is still dialing. The deadline starts at provider acceptance and defaults to 150 seconds (`CALL_RESULT_TIMEOUT_S`). After a decision, late notes stay in private memory and never update the result or replay. `line_wait` is a boolean on a `talking` call, not a status. A `confirmed` call with `hold_quantity < requested_quantity` is partial ("Held 1 of 2").

`end_reason` values: `completed`, `no_answer`, `busy`, `rejected`, `voicemail`, `silent`, `early_stop`, `cancelled`, `timeout`, `hung_up`, `wrong_number`, `error`.

### 7.3 Invariants (with the test that proves each)

| ID | Invariant | Enforced in | Test |
|---|---|---|---|
| INV-1 | Only allowlisted, consented, not do-not-call, valid Indian mobiles, in window, under caps, with both live flags | `core/dial_guard.py`, single call site in `telephony/vobiz_provider.py` | `tests/unit/test_dial_guard.py` table tests; `tests/integration/test_no_unguarded_dial.py` greps for the Make Call path `/Call/` |
| INV-2 | First agent utterance is the disclosure line | `voice/pipeline.py` bootstrap | `tests/unit/test_call_bootstrap.py` |
| INV-3 | `confirmed` only via section 8 rules | `core/verify_rules.py` | golden + unit tests |
| INV-4 | Parallel, concurrent, duration limits | orchestrator semaphores, watchdog, Vobiz `time_limit` | `tests/integration/test_limits.py` |
| INV-5 | No unmasked numbers or transcripts in logs | loguru filter in `services/logging.py` | `tests/unit/test_log_redaction.py` |
| INV-7 | Restricted medicines refused | `api/intake.py`, `api/hunts.py` | unit + e2e |
| INV-8 | Demo and replay labelled | web components | e2e text assertions |

## 8. Verification (reflection) and the decision rule

Current build. Live workers use transcript evidence without a separate model. After the numeric decision, `core/request_binding.py` compares the request with the agent read-back and shop reply. Conflicting medicine, strength or price basis can only lower a stock verdict to `needs_check`. A confirmed stock result needs spoken support to count as a hold. See `docs/API_CONTRACT.md` for the event fields.

The following model-assisted design is a target.

1. **Deterministic checks** (`core/verify_rules.py`, always run):
   - `readback_affirmed`: the first shop utterance after the agent's last read-back contains an affirmative token and no negation token (lists in `docs/CONVERSATION_DESIGN.md` section 7).
   - `numbers_match`: quantity and price in the record equal the numbers parsed (by `core/numbers.py`) from that read-back utterance.
   - `evidence_found`: every evidence quote returned by the verifier is an exact substring of the transcript.
2. **LLM verifier** (`voice/verifier.py`, `VERIFIER_PROVIDER` = `sarvam` or `gemini`): reads the full transcript and the agent's record with `playbooks/<id>/verifier_prompt.md`, returns its own field values, evidence quotes and `agrees`.
3. **Decision:**

| Decision | Conditions |
|---|---|
| `confirmed` | `in_stock` true, `hold_agreed` true, `hold_quantity` >= 1, a price, `readback_affirmed` (the first shop turn after the read-back, before the agent speaks again), `numbers_match`, the verifier does not disagree, and **non-empty, speaker-matched evidence**: at least one quote by the shop, every quote found word for word in a caption by the speaker it names. With no verifier model (live Vobiz calls in hybrid and nearby-live), the evidence is the verbatim read-back and the shop's reply from the call's own transcript (`core/transcript_evidence.py`). No evidence, no green. |
| `available` | `in_stock` true, `hold_agreed` false (explicit refusal), verifier agrees on stock (or unavailable and an in-stock evidence quote exists) |
| `no_stock` | `in_stock` false and the verifier does not say true |
| `needs_check` | anything else: missing record, missing read-back, any disagreement, ambiguous hold ("aap aa jao"), call cut mid-answer |

The verifier never upgrades a call; it can only agree or block. The decision and its reasons are stored in `calls.verification` and sent in `call.result`.

## 9. Agentic patterns used

| Pattern | Where | Notes |
|---|---|---|
| Tool use / function calling | Intake `set_request`; in-call `record_answer`, `wait_on_line`, `switch_language`, `end_call` (`playbooks/medicine_hunt/tools.json`) | Tools are the only way the LLM changes state |
| Reflection | Post-call verifier plus deterministic checks (section 8) | A second reader, different prompt, optionally a different model family |
| Plan and execute | `core/planner.py` builds the call plan; the orchestrator executes it and re-plans on referrals and "next batch" | Plan is data, logged as an event |
| Orchestrator and workers | `HuntOrchestrator` with `LiveCallWorker` and `DemoCallWorker` | Single writer; workers are disposable |
| Memory and context | Per-call context holds only the system prompt, this request and this call's transcript. Long-term memory is `stock_observations` and shop language | Calls never see other calls (privacy, focus, short prompts) |
| Guardrails | Dial guard, fixed disclosure line, tool allowlist, restricted list, time and cost caps | Code, not prompts, enforces safety |
| Human in the loop | User confirms the read-back before any dialing; live needs hold-to-confirm; `needs_check` hands the decision back to the user | |

## 10. Events

Envelope (all events, see `packages/contracts/events.schema.json`):

```json
{ "v": 1, "seq": 17, "type": "call.updated", "hunt_id": "01JD...", "at": "2026-11-26T09:00:01.500Z", "data": { } }
```

Types: `hunt.snapshot`, `hunt.updated`, `call.updated`, `call.caption`, `call.result`, `notify.updated`.

- **Ordering:** `seq` is assigned by the orchestrator, strictly increasing per hunt, persisted before publish.
- **SSE framing:** `id: <seq>`, `event: <type>`, `data: <envelope JSON>`; comment ping every 15 s.
- **First connect:** server sends `hunt.snapshot` with `seq` = current max, then live events.
- **Resume:** the browser's EventSource sends `Last-Event-ID`; the server replays events with `seq` greater than it from the DB, then continues live. Implementation: subscribe to the bus first, read the DB, then flush the buffer skipping already-sent `seq`.
- **Backpressure:** each subscriber has a bounded queue (256). If it fills, the server closes that stream; the client reconnects with `Last-Event-ID` and catches up from the DB. No event is ever silently dropped.
- **Client reducer:** `hunt-reducer.ts` ignores events with `seq` <= last applied (idempotent), applies the rest in order.

## 11. Voice pipeline and telephony

### 11.1 Vobiz facts that shape the design (checked 26 Nov 2026)

- **Why Vobiz, not Twilio (ADR-018):** Twilio's free trial blocks `<Stream>` and lets its call API run only Twilio's sample templates, so a Pipecat agent cannot run without paying; Twilio also calls India only from a foreign number. Vobiz is an Indian provider: calls go out from a Vobiz +91 number over domestic routes, with bidirectional WebSocket audio and an official Pipecat serializer.
- **Trial:** outbound only (inbound needs KYC and a dedicated number), ₹25 credit, small concurrency (a third-party guide says 3; read the real value on the console's Concurrency page and set `MAX_CONCURRENT_CALLS`). The trial caller ID is a Bengaluru `+9180...` number.
- **KYC and media anchoring:** domestic calling needs KYC (Aadhaar and PAN for an individual). Media must stay in India: never bridge a domestic call leg to an international one (the call fails with "Violates Media Anchoring").
- **Limits:** a calls-per-second (CPS) limit and a concurrency limit per account; exceeding either returns HTTP 429. We pace with `DIAL_INTERVAL_MS=1100` and cap live calls with `MAX_CONCURRENT_CALLS`. Demo and SIM tiles do not count.
- **Callbacks** (ring, answer, hangup) are signed automatically with the auth token: `X-Vobiz-Signature` (HMAC-SHA1, also covers the callback parameters) and `X-Vobiz-Signature-V2` / `-V3` (HMAC-SHA256). Vobiz retries non-200 callbacks up to 3 times, so handlers are idempotent. `Hangup` is the authoritative end-of-call signal.
- **SMS** (`ENABLE_SMS`, P1) would use Vobiz messaging with India DLT registration; not set up, keep the flag off.
- **Scale:** B2C calling in India calls for 140-series numbers and a declared caller; Vobiz offers these after KYC. Relevant only beyond consenting volunteers.

### 11.2 Placing a call (only inside `vobiz_provider.py`, only after `dial_guard`)

```python
resp = await http.post(
    f"https://api.vobiz.ai/api/v1/Account/{settings.vobiz_auth_id}/Call/",  # capital A and C, trailing slash
    headers={"X-Auth-ID": settings.vobiz_auth_id, "X-Auth-Token": settings.vobiz_auth_token},
    json={
        "from": settings.vobiz_from_number,
        "to": shop.phone_e164,
        "answer_url": f"{PUBLIC_BASE_URL}/vobiz/answer?call_id={call_id}&sig={sig}",
        "answer_method": "POST",
        "ring_url": f"{PUBLIC_BASE_URL}/vobiz/ring?call_id={call_id}",
        "hangup_url": f"{PUBLIC_BASE_URL}/vobiz/hangup?call_id={call_id}",
        "hangup_on_ring": settings.call_ring_timeout_s,   # ring timeout, 20 s
        "time_limit": settings.call_max_duration_s + 15,  # hard stop after answer
        "machine_detection": "false",
    },
    timeout=10,
)
provider_call_id = resp.json()["request_uuid"]  # equivalent to the call UUID
```

- `sig` = HMAC-SHA256(`APP_SECRET`, `call_id`) as hex; checked on the answer URL and on the media WebSocket.
- `POST /vobiz/answer` verifies the Vobiz signature and `sig`, then returns:

```xml
<Response>
  <Stream bidirectional="true" audioTrack="inbound" contentType="audio/x-mulaw;rate=8000">wss://{host}/vobiz/media?call_id={call_id}&amp;sig={sig}</Stream>
</Response>
```

  `audioTrack` must be `inbound` when `bidirectional="true"` (`both` silently sends no audio). Use 8000 Hz (24000 is unreliable). Escape `&` as `&amp;` inside the XML. No `<Record>` (ADR-014). Leave `keepCallAlive` off so the call ends when our stream ends.
- **Media WebSocket:** accept, then `start = await parse_vobiz_start(websocket)` (returns `call_id`, `stream_id`, `encoding`, `sample_rate`; the start event's media format is authoritative), check `call_id` and `sig` from the query string, then build:

```python
from pipecat_vobiz import VobizFrameSerializer, parse_vobiz_start

serializer = VobizFrameSerializer(
    stream_id=start["stream_id"], call_id=start["call_id"],
    auth_id=settings.vobiz_auth_id, auth_token=settings.vobiz_auth_token,
    params=VobizFrameSerializer.InputParams(encoding=start["encoding"], vobiz_sample_rate=start["sample_rate"]),
)  # auto_hang_up=True by default: ending the pipeline hangs up the call
transport = FastAPIWebsocketTransport(websocket, params=FastAPIWebsocketParams(
    audio_in_enabled=True, audio_out_enabled=True, add_wav_header=False, serializer=serializer))
```

  `add_wav_header=False` is required (a WAV header is played as noise).
- **Ending from outside the pipeline** (early stop of a ringing call, user cancel): the Vobiz "Hang up a call" endpoint, which also cancels a call not yet answered. Confirm its exact path in the M1 spike and record it in `docs/SPIKE_NOTES.md`.
- **Callbacks** `/vobiz/ring` and `/vobiz/hangup`: verify the signature, dedupe on (`CallUUID`, `Event`) in `idempotency_keys`, reject unknown `call_id`, answer `200` fast.

### 11.3 Pipecat pipeline per call (values from Sarvam's Pipecat production guide, Pipecat >= 1.14)

```
transport.input()  >  SarvamRealtimeSTTService  >  CaptionTap(user)  >  user_aggregator
  >  SarvamLLMService (+ tools)  >  SarvamTTSService  >  CaptionTap(agent)  >  transport.output()  >  assistant_aggregator
```

| Setting | Value | Reason |
|---|---|---|
| STT service | `SarvamRealtimeSTTService(api_key, endpointing="vad", sample_rate=8000, settings=Settings(model="saaras:v4", language=<shop language>, mode="transcribe", stream_type="fast"))` | explicit language is more accurate than detection; `stream_type="fast"` for conversation; `language` and `mode` update live mid-call |
| STT VAD tuning | start `silence_duration_ms=500`; raise `min_speech_duration_ms` if shop noise triggers turns; raise `threshold` for fans and traffic | biggest latency lever per Sarvam |
| Pipecat VAD analyzer | **none** | Sarvam's server VAD drives turns; two VADs fight |
| Turn strategies | start `ExternalUserTurnStartStrategy()`; stop `ExternalUserTurnStopStrategy(timeout=0.2, wait_for_transcript=True)` | only try `MinWordsUserTurnStartStrategy(min_words=2, use_interim=True)` if "haan" causes false barge-in, and first prove single-word answers still register |
| Aggregator | `user_idle_timeout=8.0` with a re-prompt handler that is paused during line wait; `user_turn_stop_timeout=3.0` | dead-air recovery |
| LLM | `SarvamLLMService(settings=Settings(model="sarvam-105b", reasoning_effort="none", system_instruction=<rendered call_prompt.md>))`, `max_tokens` about 150 | reasoning on by default adds seconds; `"none"` (string) turns it off |
| TTS | `SarvamTTSService(api_key, settings=Settings(model="bulbul:v4-flash", voice=<persona>, language=<lang>, pace=1.0, min_buffer_size=30), sample_rate=8000)` | v4 must be set explicitly; 8 kHz matches the phone stream; 30 is the minimum buffer |
| Pipeline params | `PipelineParams(audio_in_sample_rate=8000, audio_out_sample_rate=8000, enable_metrics=True, enable_usage_metrics=True)` | metrics feed NFR-2 |
| Worker | `PipelineWorker(..., observers=[MetricsLogObserver(), MetricsCollector()], processor_unusable_policy=ProcessorUnusablePolicy.END)` | a dead STT ends the call instead of leaving silence |
| STT failure | handle `on_usable_changed(False)`: mark call `failed`, end | NFR-11 |

Notes:

- Settings go inside `settings=`; voice or language passed as constructor kwargs are silently ignored by some services.
- Voices: Bulbul v4 persona ids look like `<name>_<lang>_<style>` (for example `simran_en_customer`). Pick conversational personas for Hindi and Telugu by listening on a real phone (Q4). Set them in `.env`.
- Greeting: after the stream starts, wait up to `greeting_wait_ms` (1500) for the shop's "hello"; then speak `lines.yaml: agent.greeting` with a `TTSSpeakFrame` and add it to the context as an assistant message. If measured first audio exceeds 1.0 s (NFR-1), switch to pre-synthesized 8 kHz audio from the TTS cache.
- Line wait: `wait_on_line` sets `line_wait=true` for up to `LINE_WAIT_MAX_S`, pauses the idle re-prompt, and emits `call.updated`. Any shop speech clears it.
- Language switch: `switch_language` updates STT `language` live (documented live-updatable) and TTS `language`; verify the TTS update path in the spike.
- Captions: `CaptionTap` is a small `FrameProcessor` that forwards every frame and emits a caption signal for final user transcriptions and for spoken agent text. Interim transcripts are ignored in P0.
- Function calling: register handlers with `llm.register_function(...)` and pass the tools from `tools.json` in the LLM context. Check the current Pipecat function-calling API in the spike and record it in `docs/SPIKE_NOTES.md`.

### 11.4 Provider interface (ADR-003)

```python
class TelephonyProvider(Protocol):
    async def place_call(self, call_id: str, to_e164: str) -> str: ...      # returns provider sid
    async def cancel_call(self, sid: str) -> None: ...
    async def complete_call(self, sid: str) -> None: ...
    def validate_webhook(self, url: str, params: dict[str, str], signature: str) -> bool: ...
```

Vobiz is the implementation (ADR-018). Twilio, Exotel and Plivo also have Pipecat serializers, so another provider stays a contained change in `app/telephony/` and the media endpoint.

## 12. Reliability

### 12.1 Timeouts

| Operation | Timeout | Retry |
|---|---|---|
| Sarvam STT REST (intake, audio <= 30 s) | 15 s | 1 retry on timeout or 5xx |
| Sarvam chat (parse) | 10 s | 1 retry; then clarify fallback |
| Sarvam TTS REST (read-back, result) | 10 s | 1 retry; cache by `sha256(text+lang+voice)` |
| Vobiz Make Call | 10 s | up to 3 on 429 or 5xx, exponential backoff 0.5 s base, 4 s cap, full jitter |
| Vobiz hang up | 5 s | 2 |
| Ring | `CALL_RING_TIMEOUT_S` 20 s, sent as `hangup_on_ring` | none (P2: one retry after 2 min) |
| Call | `CALL_MAX_DURATION_S` 90 s soft (agent wraps up at 80 s), Vobiz `time_limit` 105 s hard | none |
| Line wait | `LINE_WAIT_MAX_S` 60 s | one "are you there?" |
| Greeting wait | 1.5 s | |
| In-call idle | 8 s re-prompt, second idle ends the call | |
| Verifier | 8 s | none; decision rule handles "unavailable" |
| Hunt | `HUNT_MAX_DURATION_S` 300 s | |
| SSE | ping 15 s; client backoff 1, 2, 4, 8, 10 s | |

### 12.2 Circuit breakers (`services/breaker.py`)

One breaker per dependency: `sarvam_stt_rest`, `sarvam_chat`, `sarvam_tts_rest`, `vobiz_rest`, `verifier`. Open after 5 consecutive failures within 60 s, half-open after 30 s. Effects:

- `vobiz_rest` or any Sarvam breaker open: new live hunts get 503 `live_unavailable`; the web offers "Run the demo instead".
- `verifier` open: the decision rule uses the deterministic-only path.

### 12.3 Watchdog

A 1 s loop in `orchestrator/registry.py` ends any call older than `CALL_MAX_DURATION_S + 15` and any hunt older than `HUNT_MAX_DURATION_S + 30`, emitting `failed` or `stopped` with `end_reason=timeout`. Nothing can hang a hunt.

### 12.4 Fallbacks

| Failure | Fallback |
|---|---|
| Mic permission denied | Focus the text box with the Wispr Flow hint |
| STT returns empty twice | Text box |
| Live unavailable on stage | Replay the rehearsal hunt (`/r/<share_id>`), labelled as a replay |
| TTS for a fixed line fails | Cached audio from the last successful synthesis (disk cache) |
| SSE drops | Auto-resume with `Last-Event-ID` |
| Callback call fails | Result stays in the app; notification row marked `failed` and retried up to 3 times |

### 12.5 Process model

One instance of the voice service. Hunts live in memory in their orchestrator and in the DB. A restart marks in-flight hunts `failed` with `end_reason=error` at startup (calls are ended by Vobiz `time_limit`). Horizontal scaling would need hunt-to-instance routing or a distributed lock; out of scope (ADR-006).

## 13. Observability

- **Logs:** JSON lines via loguru (`LOG_FORMAT=json`, `pretty` locally). Fields: `ts`, `level`, `msg`, `hunt_id`, `call_id`, `shop_id`, `provider_sid`, `event`, `duration_ms`. A filter masks phone numbers (`+91******1234`) and drops tokens. Transcripts are never logged; they exist only as `call.caption` events with retention.
- **Metrics:** collected per call from Pipecat `MetricsFrame`s (TTFB for STT, LLM, TTS; usage) plus our timings: `ring_s`, `answered`, `first_audio_ms`, `reply_latency_ms` (p50, p95), `talk_s`, outcome. Per hunt: `time_to_first_ring_s`, `time_to_found_s`, calls placed, answer rate. Exposed at `GET /api/admin/metrics` (admin token) and summarized in `docs/SPIKE_NOTES.md` after each test session.
- **Correlation:** `hunt_id` and `call_id` on every log line and event; Vobiz call UUID stored on the call.
- **Demo SLOs:** NFR-1 to NFR-5 in `PRODUCT.md`. INV-1 violations: zero, ever.

## 14. Configuration

All settings come from environment variables, documented in `.env.example` (the single list). `app/settings.py` validates them at startup and refuses to start live mode with missing keys, empty voices or an empty allowlist. `GET /api/config` exposes the safe subset to the web.

Feature flags: `APP_MODE`, `LIVE_DIAL_ENABLED`, `VERIFIER_PROVIDER`, `ENABLE_CALLBACK_CALL`, `ENABLE_SMS`, `ENABLE_CAPTION_TRANSLATION`. Flags are read at startup; changing one needs a restart (simple and predictable). The global kill switch is planned. The current API supports per-hunt cancellation.

## 15. Deployment

| Piece | Where | Notes |
|---|---|---|
| Web | Vercel, project root `apps/web` | env: `NEXT_PUBLIC_VOICE_API_URL`, `NEXT_PUBLIC_SITE_URL`, optional analytics ids |
| Voice service | A host with long-lived WebSockets and a region near India (Singapore or Mumbai), for example Railway, Render or Fly.io; Docker image from `apps/voice/Dockerfile` | exactly one instance; health check `/healthz`; set `PUBLIC_BASE_URL` to its HTTPS URL; `TRUST_PROXY_HEADERS=true` |
| Database | Supabase Postgres in the Mumbai region for deployed; SQLite file for local | asyncpg URL `postgresql+asyncpg://...`; with Supabase's transaction pooler (port 6543) set `statement_cache_size=0` |
| Local tunnel | ngrok or cloudflared to port 8000 | free ngrok URLs change on restart; update `PUBLIC_BASE_URL` |

Do not run the voice service on serverless functions: calls need persistent WebSockets and in-memory orchestrators.

## 16. System design concepts: applied and skipped

**Applied**

| Concept | Where |
|---|---|
| Rate limiting | per-IP token buckets on intake and hunt creation; per-shop and global daily call caps; dial pacing |
| Caching | TTS cache for read-backs and fixed lines; playbooks and catalog cached at startup |
| Idempotency | `Idempotency-Key` on `POST /api/hunts`; Vobiz callback dedupe on (`CallUUID`, `Event`); reducer ignores old `seq` |
| Event-driven, pub/sub | per-hunt event bus; workers to orchestrator via signals |
| Event sourcing (light) | append-only `events` table; snapshot plus replay |
| Webhooks | Vobiz callbacks (ring, answer, hangup), signature-validated |
| SSE | dashboard updates with resume |
| WebSockets | Vobiz audio streams only |
| Timeouts, retries, exponential backoff with jitter | section 12.1 |
| Circuit breakers | section 12.2 |
| Dead-letter queue | `notifications` rows with `failed` status, retried by a job |
| Backpressure | bounded subscriber queues; dial semaphore; provider CPS pacing |
| Race-condition control | single-writer orchestrator; conditional updates; unique constraints |
| Health checks | `/healthz` (process), `/readyz` (DB, playbooks, allowlist, keys present) |
| Structured logging, metrics, correlation ids | section 13 |
| SLOs | NFR table |
| Feature flags | section 14 |
| Secrets management | env vars only; `.env` gitignored; host secret stores |
| DB migrations | Alembic, one migration per schema change |
| Input validation | zod at the web boundary, pydantic at the API |
| CORS | only `WEB_ORIGIN` |
| CSRF | not cookie-authenticated, so classic CSRF does not apply; tokens travel in headers or query |
| XSS | React escaping; transcripts rendered as text only; strict CSP |
| SQL injection | SQLAlchemy bound parameters only |
| SSRF | the server never fetches user-supplied URLs |
| Data retention and minimization | section 13, `SECURITY.md` |
| Graceful degradation | section 12.4 |

**Skipped on purpose (hackathon scale, one region, one instance)**

Sharding, read replicas, consistent hashing, CDN for the API, message brokers (Kafka, RabbitMQ), Kubernetes, service mesh, multi-region failover, distributed locks, CQRS read stores, GraphQL, gRPC, OAuth and user accounts. Each becomes relevant only after real traffic.

## 17. References

- Sarvam, Build a Voice Agent using Twilio (pipeline settings still apply; telephony differs): https://docs.sarvam.ai/api/integration/build-voice-agent-with-twilio
- Sarvam, Build a Voice Agent using Vobiz: https://docs.sarvam.ai/api/integration/build-voice-agent-with-vobiz
- Sarvam, Pipecat Production Guide: https://docs.sarvam.ai/api/integration/pipecat-production-guide
- Sarvam voices (Bulbul v4 Flash personas): https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/voices
- Pipecat docs: https://docs.pipecat.ai and serializers: https://docs.pipecat.ai/api-reference/server/services/serializers/introduction
- Vobiz x Pipecat reference repo (dial-out pattern): https://github.com/vobiz-ai/Vobiz-X-Pipecat
- Vobiz + Pipecat: https://www.vobiz.ai/docs/integrations/pipecat and the serializer: https://pypi.org/project/pipecat-vobiz/
- Vobiz Make Call API: https://www.vobiz.ai/docs/call/make-call
- Vobiz Stream XML: https://www.vobiz.ai/docs/xml/stream
- Vobiz callbacks and signatures: https://www.vobiz.ai/docs/concepts/callbacks
- Vobiz domestic calling (caller ID, media anchoring, KYC): https://www.vobiz.ai/docs/faq/domestic-calling-india
- Twilio trial limits (why we left Twilio): https://www.twilio.com/docs/usage/trials/try-out-voice
- Next.js: https://nextjs.org/docs
- Motion for React: https://motion.dev/docs/react
