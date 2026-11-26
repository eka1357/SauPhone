# Sau Phone

**Ek baar bolo, sau jagah phone.** Say once what medicine you need and where. Sau Phone phones nearby chemists at the same time, in their language, and tells you who has it on hold for you.

Built for the Scaler x Wispr Flow "Build Out Loud" hackathon (India Runs on Voice).

> Status: planning and documentation complete (26 Nov 2026). Code is built milestone by milestone from `IMPLEMENTATION_PLAN.md`.

## Why

When a medicine is scarce (chemotherapy drugs in a shortage, rabies immunoglobulin after a dog bite), families find it by calling shop after shop for hours or days. Stock lives in each chemist's head, not on any server, so no app can read it. A phone call can. Sau Phone makes those calls for you, in parallel, and never marks a shop as found without a read-back and a second check.

## How it works

1. **Say it** by voice, or dictate with Wispr Flow into the text box: "Papa ke liye Cisplatin 50 mg injection chahiye, do vial, Ameerpet ke paas, kal subah tak. Naam Ravi."
2. **Read-back:** the app repeats the request in your language; you confirm.
3. **Eight calls at once:** an AI agent calls up to 8 chemists, in Hindi, Telugu or English, says it is an AI in its first sentence, asks stock, quantity, price and a hold under your first name, and reads the answer back.
4. **Early stop:** the moment the need is covered, the other calls are thanked and ended.
5. **Result:** "Mil gaya. Sai Medicals, bus stop ke paas, do vial, 420 rupaye ek, kal subah 9 baje tak aapke naam pe."

Every call is visible live (status, timer, bilingual captions). Demo mode replays scripted shops through the real engine, so the product works with no phone lines.

## Architecture in one picture

```
Browser (Next.js) --REST/SSE--> Voice service (FastAPI + Pipecat) --REST/WSS--> Twilio --PSTN--> shop phones
                                         |                                         
                                         +--> Sarvam: Saaras v4 STT, sarvam-105b LLM, Bulbul v4 TTS
                                         +--> Postgres or SQLite (event log, hunts, calls, ledger)
```

Details: `ARCHITECTURE.md`. Decisions: `docs/DECISIONS.md`.

## Quickstart (after milestone M0)

Prerequisites: Node.js LTS (24+), pnpm (Corepack), uv, Python 3.12. See `docs/SETUP_ACCOUNTS.md`.

```bash
git clone <repo> sau-phone && cd sau-phone
cp .env.example .env          # set SARVAM_MOCK=true to run the demo with no keys; add SARVAM_API_KEY for real voice intake
pnpm install
uv sync --project apps/voice
pnpm db:migrate && pnpm seed
pnpm dev                      # web http://localhost:3000, voice http://localhost:8000
```

Open http://localhost:3000/app, pick the "Found" scenario, tap "Use example", confirm.

**Live mode** (real calls, consenting numbers only): read `SECURITY.md` first, then set `APP_MODE=live`, `LIVE_DIAL_ENABLED=true`, Twilio keys, `PUBLIC_BASE_URL` (tunnel), `LIVE_ACCESS_CODE`, and fill `data/allowlist.csv` with consent records.

## Repository guide

| Path | What |
|---|---|
| `AGENTS.md` | Rules and pointers for coding agents (always loaded by Antigravity) |
| `PRODUCT.md` | Problem, users, scope, requirements (FR, NFR), acceptance criteria, metrics, assumptions |
| `ARCHITECTURE.md` | Components, stack, data model, state machines, verification, events, voice pipeline, reliability |
| `DESIGN_SYSTEM.md` | Principles, tokens, typography, motion, components, screens, microcopy, accessibility |
| `IMPLEMENTATION_PLAN.md` | Dated milestones, tasks, acceptance, agent prompts, Round 2 protocol, cut list, risks |
| `SECURITY.md` | Dialing safety, consent, privacy, threat model, incident response |
| `docs/API_CONTRACT.md` | REST endpoints and SSE events between web and voice |
| `docs/CONVERSATION_DESIGN.md` | How the agent talks: stages, branches, lines, numbers, personas |
| `docs/DECISIONS.md` | Architecture decision records |
| `docs/TESTING.md` | Test strategy, required tests, live test scripts, CI |
| `docs/SETUP_ACCOUNTS.md` | Tools, accounts, keys, deployment, allowlist |
| `docs/DEMO_SCRIPT.md` | Video and finale scripts, fallback ladder, Q&A, stage checklist |
| `docs/LAUNCH_CHECKLIST.md` | Website pre-launch (20 items), submission, privacy gate |
| `docs/SPIKE_NOTES.md` | Findings from real calls (Pipecat APIs used, latency, voices) |
| `packages/contracts/` | `events.schema.json`, the single source of truth for events, and fixtures |
| `playbooks/` | Use-case config, prompts, fixed lines and tools (`medicine_hunt`) |
| `data/` | Demo shops and scenarios, medicine catalog, allowlist format, golden test cases |
| `.agents/` | Antigravity rules (by area) and skills (`/verify-milestone`, `/run-shop-simulator`, `/adapt-playbook`, `/add-ui-component`, `/stage-rehearsal`) |

## Safety

- The agent says it is an AI in its first sentence and whenever asked.
- Real calls only to numbers whose owners agreed in advance, inside shop hours, with daily caps and a kill switch.
- Shops hear only the requester's first name. No call recording; transcripts deleted after 7 days.
- No medical advice and no substitutes. Controlled (NDPS) medicines are refused.
- Never "found" without the shop confirming a read-back and a second check.

## Built with

Sarvam AI (Saaras v4, sarvam-105b, Bulbul v4), Pipecat, Twilio, Next.js, Tailwind CSS, Motion, FastAPI. Prompts dictated with Wispr Flow.

## Team

(Add names and roles.) Voice lead: A. Web lead: B.

## License

MIT (change before publishing if the team prefers otherwise).
