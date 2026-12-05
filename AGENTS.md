# AGENTS.md

Guide for coding agents (Antigravity, Gemini, Claude, Cursor) working on **Sau Phone**. This file is always loaded. Keep it under 12 KB; put detail in the linked docs.

## 1. What we are building

Sau Phone ("Ek baar bolo, sau jagah phone"): a family member says once, by voice or Wispr Flow dictation, which medicine they need and where. An AI agent phones up to 8 nearby chemists **in parallel**, in each shop's language (Hindi, Telugu, English, code-mixed), discloses it is an AI in its first sentence, asks stock, quantity, price and a hold under the user's first name, reads the answer back, and stops the other calls the moment the need is covered. The user sees every call live and hears the result.

Hackathon: Scaler x Wispr Flow, Round 2 "Build for Bharat". Submission by 30 Nov 2026 11:59 pm (public repo that starts with one command and no keys, a 3-minute video, a pitch deck PDF), shortlist 2 Dec, finale 13 Dec. The calling engine is generic ("playbooks"), so it can be pointed at other problems.

## 2. Read before you code

| Before you... | Read |
|---|---|
| start any task | `IMPLEMENTATION_PLAN.md` (current milestone, task order, acceptance) |
| touch requirements or scope | `PRODUCT.md` (requirement IDs FR-*, AC-*) |
| write backend, data, events | `ARCHITECTURE.md`, `docs/DECISIONS.md` |
| change web/voice interfaces | `docs/API_CONTRACT.md`, `packages/contracts/events.schema.json` |
| write any UI | `DESIGN_SYSTEM.md` |
| touch prompts, call logic, lines | `docs/CONVERSATION_DESIGN.md`, `playbooks/` |
| touch dialing, phone numbers, logs, secrets | `SECURITY.md` |
| write tests | `docs/TESTING.md` |
| set up keys and accounts | `docs/SETUP_ACCOUNTS.md`, `.env.example` |

Area rules load automatically from `.agents/rules/` (web, voice, playbooks, safety, testing). Skills live in `.agents/skills/` (`/verify-milestone`, `/run-shop-simulator`, `/adapt-playbook`, `/add-ui-component`, `/stage-rehearsal`).

## 3. Repo map

```
apps/web/            Next.js 16 App Router, TypeScript, Tailwind v4, shadcn/ui, Motion
apps/voice/          Python 3.12, FastAPI, Pipecat >= 1.14, Vobiz (phone calls), Sarvam (STT, LLM, TTS)
packages/contracts/  events.schema.json: the single source of truth for SSE events
playbooks/           one folder per use case: yaml config, prompts, fixed lines, tool schemas
data/                demo scenarios, demo shops, medicine catalog, golden test cases
docs/                API contract, conversation design, decisions, testing, setup, demo, launch
```

`apps/web` and `apps/voice` are created in milestone M0. Do not invent other top-level folders.

## 4. Commands (defined in M0; keep these names)

```bash
pnpm install                 # web + contracts deps (root workspace)
uv sync --project apps/voice # voice deps
pnpm dev                     # web :3000 and voice :8000 together
pnpm dev:web | pnpm dev:voice
pnpm check                   # lint + typecheck + unit tests, both apps. Must pass before "done"
pnpm e2e                     # Playwright demo flow + axe accessibility scan
pnpm simulate                # text-mode chemist personas vs the call agent (no phone, no audio)
pnpm db:migrate              # alembic upgrade head
pnpm seed                    # load data/shops.demo.json and data/medicines.seed.json
```

Python directly: `uv run --project apps/voice pytest`, `... ruff check .`, `... ruff format .`, `... mypy app`.

## 5. Non-negotiable rules

These are product invariants. Code that can violate one needs a test proving it cannot.

1. **INV-1 Dial guard.** No outbound call unless `APP_MODE=live` AND `LIVE_DIAL_ENABLED=true` AND the number is in the allowlist with recorded consent AND not marked do-not-call AND inside the call window AND under daily caps. In nearby-live (ADR-020) the allowlist is replaced by `can_dial_nearby`: do-not-call list, 1 call per number per day, consent asked first on the call. All dialing goes through `app/core/dial_guard.py`. The Vobiz Make Call request exists only in `app/telephony/vobiz_provider.py`.
2. **INV-2 AI disclosure.** The agent's first sentence on every call says it is an AI assistant. It is a fixed line from `playbooks/*/lines.yaml`, not LLM output.
3. **INV-3 Never green without proof.** A call is `confirmed` only if the shop affirmed a read-back AND deterministic checks pass AND the verifier agrees (rules in `ARCHITECTURE.md` section 8). Otherwise `needs_check`.
4. **INV-4 Bounded.** At most `MAX_PARALLEL_CALLS` per hunt, `MAX_CONCURRENT_CALLS` globally, `CALL_MAX_DURATION_S` per call, `HUNT_MAX_DURATION_S` per hunt. A watchdog ends anything that overruns.
5. **INV-5 Privacy.** Shops hear only the requester's first name. Never log phone numbers unmasked, transcripts, tokens or keys. No call audio recording.
6. **INV-6 No medical advice.** The agent never advises, never suggests substitutes. A substitute offered by a shop is shown to the user with "ask your doctor".
7. **INV-7 Restricted medicines.** Refuse hunts for medicines flagged `restricted: true` in `data/medicines.seed.json`.
8. **INV-8 Demo is honest.** Demo mode and simulated tiles are always labelled. Never present a replay or simulation as a live call.
9. **Secrets.** Never commit `.env`, real phone numbers or `data/allowlist.csv`. Use `.env.example` placeholders.

## 6. Conventions (details in `.agents/rules/`)

- TypeScript strict, no `any`, no non-null `!` on external data. Validate every API payload with zod at the boundary.
- Python: full type hints, pydantic v2 models, async I/O only, no blocking calls on the event loop, `ruff` + `mypy`.
- UI uses design tokens only (no raw hex, no ad-hoc durations). Motion via `motion/react` presets in `apps/web/src/lib/motion.ts`.
- Server components by default; `"use client"` only for interactive leaves.
- All user-facing copy lives in `apps/web/src/content/{en,hi,te}.ts`. All agent speech lives in `playbooks/`.
- New dependency? Only if the plan or a doc calls for it. Add it to the dependency table in `ARCHITECTURE.md` with a one-line reason.
- Conventional Commits (`feat(voice): ...`, `fix(web): ...`). One logical change per commit.
- Names are fixed by the contract: hunt statuses, call statuses, event types, env vars. Never rename them in one place only.

## 7. How to work a task

1. Open the milestone in `IMPLEMENTATION_PLAN.md`; take the next unchecked task only.
2. Restate the task, the requirement IDs it serves and the files you will touch.
3. Build the smallest vertical slice that can be tested. Demo mode first, live second.
4. Write or update tests (see `docs/TESTING.md`). Run `pnpm check`.
5. For UI, look at the page in the browser at 360 px and 1280 px, light and dark, with reduced motion on.
6. Update any doc whose behavior you changed (contract, env vars, statuses, decisions) in the same change.
7. Tick the task and report: what changed, how you verified it, anything left open.

## 8. Definition of done

- `pnpm check` passes; e2e passes when UI or contract changed.
- Acceptance criteria for the task are met and shown (test output, screenshot, or log excerpt).
- No new warnings in browser console or server logs during the demo flow.
- Docs and `.env.example` match the code.

## 9. When unsure

- External APIs change. Check `docs/SPIKE_NOTES.md` (ground truth from real calls, filled in M1) and the official docs linked in `ARCHITECTURE.md` section 17 before writing integration code. Do not guess parameter names.
- Prefer the simpler option that keeps demo mode working.
- Stop and ask the human only for: secrets and accounts, spending money, calling a real number, deleting data, or changing a product invariant.

## 10. Do not

- Do not call real numbers from tests, scripts or the simulator.
- Do not add GSAP, Barba.js, three.js, Redux or a second animation or state library.
- Do not use em dashes in user-facing copy.
- Do not put transcripts, phone numbers or medicine searches in analytics events.
- Do not weaken a test to make it pass.
