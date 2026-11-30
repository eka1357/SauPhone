# Sau Phone

**Ek baar bolo, sau jagah phone.** Say once which medicine you need and where. Sau Phone phones the chemists near you at the same time, in Hindi, Telugu or English, and tells you who has it, at what price, and who will keep it for you.

Built by team **ARmy ANts** (Hyderabad) for the Scaler x Wispr Flow hackathon, Round 2: Build for Bharat.

**Demo video (2.5 min): <https://youtu.be/JM8_YkjWP_A>.** It shows one real call to our own phone inside the parallel hunt, then the full keyless demo. Pitch deck: [PDF](docs/pitch-deck/Sau-Phone-Pitch-Deck.pdf).

![Sau Phone phones eight shops at the same time and shows every call live](docs/img/02-hunt.png)

## Why

When a medicine is scarce (a chemotherapy drug in a shortage, rabies immunoglobulin after a dog bite), families find it by calling shop after shop for hours or days. Stock lives in each chemist's head, not on any server, so no app can read it. A phone call can. Sau Phone makes those calls for you, in parallel, and never shows a shop as "found" until it has said yes to a read-back.

## Run it in 60 seconds, no keys

You need [Docker](https://www.docker.com/products/docker-desktop/) and nothing else: no `.env` file, no API keys, no database server, no phone line.

```bash
git clone https://github.com/eka1357/SauPhone.git
cd SauPhone
docker compose up --build
```

Then open <http://127.0.0.1:8000>. Tap the first example ("Cisplatin 50 mg, found at Sai Medicals"), then **Yes, start calling the shops**. Eight shops light up, the captions stream in, and about half a minute later you get the result.

The first build installs the Python packages (a few minutes). Later starts take seconds. If port 8000 is taken, run `PORT=8080 docker compose up --build` and open port 8080. Stop with Ctrl+C, then `docker compose down`.

Prefer no Docker? See [Run without Docker](#run-without-docker).

## What you will see

1. **Say it.** Tap the microphone and speak, or type, or dictate with [Wispr Flow](https://wisprflow.ai) into the text box. Hindi, Telugu, English and the code-mixed way people actually talk all work: "Papa ke liye Cisplatin 50 mg injection chahiye, do vial, Ameerpet ke paas, kal subah tak. Naam Ravi."
2. **Read-back.** The page repeats the request in your language ("Is this right?") and asks one question if something is missing (strength, name). Nothing is dialed until you confirm.
3. **Eight calls at once.** Every shop is a live tile: ringing, talking, bilingual captions, a line-wait counter. The agent says it is an AI in its first sentence, asks for stock, quantity and price, and asks for a hold under your first name.
4. **Early stop.** The moment the need is covered, the other calls are thanked and ended.
5. **Result.** "Mil gaya. Sai Medicals, bus stop ke paas, do vial, 420 rupaye ek, kal subah 9 baje tak aapke naam pe." Shown and, if you like, spoken aloud.

| Ask | The result |
|---|---|
| ![Ask in your own words: speak, type or dictate with Wispr Flow](docs/img/01-ask.png) | ![Held for you at Sai Medicals, with price, total and hold time](docs/img/03-result.png) |

Handy links while testing: `/?demo=found&speed=4` runs the whole found scenario by itself at 4x, `/?demo=not_found` runs the one where no shop has the medicine, and "Copy replay link" on a finished hunt gives a link that replays it (your name is cut to an initial).

## What is real and what is simulated

Demo mode is labelled on every screen. The shops, their voices and their stock are simulated. Everything between your sentence and the result is the real code.

| Part | In this release |
|---|---|
| Intake parser: Hindi, Telugu, English and mixed script, quantity, strength, area, deadline, name, follow-up questions, restricted-medicine refusal | Real. Rule based, driven by a lexicon in `playbooks/medicine_hunt/intake_lexicon.yaml`. No model key needed. |
| Hunt engine: up to 8 calls in parallel, per-call state machine, early stop, time limits, cancel, event log | Real (`apps/voice/app/core/`). |
| Verification: a shop is `confirmed` only after it affirms a read-back and deterministic checks pass | Real (`verify_rules.py`), tested. |
| Live updates to the page over Server-Sent Events, replay and share links | Real. The event contract is `packages/contracts/events.schema.json`. |
| Shop calls in the demo | Simulated. Two recorded searches (Cisplatin found, rabies immunoglobulin not found) are replayed through the engine. Other medicines parse correctly but cannot start a demo hunt, and the page says so. |
| Voice in and out in the browser | Browser speech (Chrome or Edge work best). Typing and Wispr Flow always work. |
| Real phone calls (Vobiz) | Provider, dial guard, signed callbacks and a supervised dial test are built and tested, and were used for the real calls on 29 and 30 Nov 2026. Switched off in the image. |
| Speech pipeline for a live shop conversation (Sarvam speech-to-text, LLM, text-to-speech over Pipecat) | Built (M1.2). First real call on 29 Nov 2026, to our own phone: a full Hindi conversation with the AI disclosure first, the language model's first token in 0.24 to 0.59 s per turn, the answers saved as data, and a clean hang-up. On 30 Nov it ran inside the parallel hunt (hybrid live mode): one tile was a real call to our own phone, the other seven were labelled simulations. The AI disclosed itself, asked for stock, price and a hold, and read the order back. It did not hear a clear yes to the read-back, so the call stayed "needs a check" instead of turning green. Making that yes reliable on real calls is the open item. Switched off in the image. |

## How it works

```mermaid
flowchart LR
    U["You: voice, typing or Wispr Flow"] --> P["Intake parser (hi, te, en)"]
    P --> R["Read-back: is this right?"]
    R --> H["Hunt engine: up to 8 calls in parallel"]
    H --> C1["Call: shop 1"]
    H --> C2["Call: shop 2"]
    H --> C8["Call: shop 8"]
    C1 --> V["Verifier: read-back plus rules"]
    C2 --> V
    C8 --> V
    V -->|need covered| S["Stop the other calls"]
    V --> O["Result and live events over SSE"]
    S --> O
```

A call worker is a plug-in. In demo mode it replays a recorded shop conversation. In live mode it is a Pipecat pipeline on a Vobiz phone line. The engine, the verifier and the page do not know the difference, which is why the demo exercises the real product logic. Details: [ARCHITECTURE.md](ARCHITECTURE.md), [docs/API_CONTRACT.md](docs/API_CONTRACT.md), [docs/DECISIONS.md](docs/DECISIONS.md) (ADR-019 explains the one-container page).

## Safety rules the code enforces

| Rule | Where it is enforced and tested |
|---|---|
| **INV-1 Dial guard.** No real call unless the app is in live mode, live dialing is switched on, the number is on a consent allowlist, it is inside the call window and under the daily caps. | `app/core/dial_guard.py`, `tests/unit/test_dial_guard.py`, `tests/integration/test_no_unguarded_dial.py` |
| **INV-2 AI disclosure.** The first sentence of every call says it is an AI assistant. It is a fixed line, not model output. | `playbooks/medicine_hunt/lines.yaml` |
| **INV-3 Never green without proof.** `confirmed` needs a shop yes to the read-back plus the rule checks. Otherwise the call is `needs_check`. | `app/core/verify_rules.py`, `tests/unit/test_hunt_engine.py`, `tests/js/reducer.test.mjs` |
| **INV-4 Bounded.** Parallel calls, call length and hunt length are capped. | `app/core/orchestrator.py` |
| **INV-5 Privacy.** Shops hear only your first name. Phone numbers and tokens are masked in logs. No call audio is recorded. | `app/services/logging.py`, `tests/unit/test_log_redaction.py`, `tests/unit/test_access_log_redaction.py` |
| **INV-6 No medical advice.** The agent never advises and never suggests substitutes. | Fixed lines in `playbooks/medicine_hunt/lines.yaml`; the live prompt forbids advice (`call_prompt.md`) |
| **INV-7 Restricted medicines.** Hunts for flagged (controlled) medicines are refused. | `data/medicines.seed.json`, `tests/unit/test_hunts_api.py` |
| **INV-8 Demo is honest.** Demo mode and simulated shops are always labelled. | `app/static/`, `tests/unit/test_static_ui.py` |

More: [SECURITY.md](SECURITY.md).

## Run without Docker

You need Python 3.12 or newer and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --project apps/voice
uv run --project apps/voice uvicorn app.main:create_app --factory --port 8000
```

Open <http://127.0.0.1:8000>.

## Tests and checks

```bash
cd apps/voice
uv run pytest -q                                   # backend, API and contract tests
uv run ruff check . && uv run ruff format --check .  # lint and formatting
uv run mypy app                                    # types
cd ../..
node --test "apps/voice/tests/js/*.test.mjs"       # page logic, replayed against the recorded event log (Node 22+)
python scripts/smoke.py http://localhost:8000      # end to end against a running server, standard library only
```

GitHub Actions runs the same checks on every push (`.github/workflows/ci.yml`), plus a fresh-clone gate (`docker-smoke.yml`): no `.env`, no keys, `docker compose up --build`, then `scripts/smoke.py` against the container.

## Live mode (real phone calls)

Off in the Docker image on purpose. The pieces that exist: the Vobiz provider (`app/telephony/vobiz_provider.py`), the dial guard, signed webhook callbacks (`app/api/vobiz_webhooks.py`), the live Pipecat and Sarvam conversation pipeline (`app/voice/pipeline.py`, wired to `WS /vobiz/media`), and `app/tools/dial_test.py` for one supervised test call to your own allowlisted number. Real calls need `APP_MODE=live`, `LIVE_DIAL_ENABLED=true`, Vobiz credentials, `SARVAM_API_KEY`, a Bulbul v4-flash voice for the call language (`SARVAM_TTS_VOICE_HI`, `SARVAM_TTS_VOICE_TE`, or `SARVAM_TTS_VOICE`), a public `PUBLIC_BASE_URL` and consenting numbers in `data/allowlist.csv` (gitignored; format in `data/allowlist.example.csv`). Read [SECURITY.md](SECURITY.md) and [docs/SETUP_ACCOUNTS.md](docs/SETUP_ACCOUNTS.md) first. The first real test call (29 Nov 2026, to our own phone) ran the whole conversation end to end. On 30 Nov the hybrid hunt ran live: set `LIVE_SHOP_ID` to an allowlisted volunteer and one tile becomes a real call to that number, labelled REAL CALL, while the other seven stay labelled simulations. Making the read-back yes reliable on real calls is the next step.

Set `LIVE_ACCESS_CODE` in `.env` whenever the tunnel is running, and open the page with `?code=<LIVE_ACCESS_CODE>` so only your browser can start a live hunt.

## Third-party dependencies

| Dependency | Used for | In the demo image |
|---|---|---|
| Sarvam AI (Saaras speech-to-text, Sarvam LLM, Bulbul text-to-speech) | Indian-language speech on live calls and optional server-side voice | No key needed. Unused in demo mode. |
| Vobiz | Indian phone numbers and outbound calls | Unused in demo mode. |
| Pipecat (open source) | Real-time voice pipeline framework | Installed, not run in demo mode. |
| Browser speech APIs (Chrome, Edge) | Microphone input and spoken read-back in the demo | Free. The browser vendor's speech service hears the audio, so use typing if that matters. |
| Wispr Flow | Optional dictation into the text box | Optional. |
| GSAP 3 and SplitText (GreenSock, free standard license) | Page animation | Copied into `apps/voice/app/static/vendor/` and served by the app, so the page needs no CDN. |
| Inter, Libre Baskerville, Noto Sans Devanagari, Noto Sans Telugu (SIL Open Font License) | Page type, including Hindi and Telugu | Bundled in `apps/voice/app/static/fonts/` with their license texts. |

Costs, rate limits and fallbacks for each are in the [pitch deck](docs/pitch-deck/Sau-Phone-Pitch-Deck.pdf).

## Repository guide

| Path | What |
|---|---|
| `apps/voice/app/core/` | Hunt engine, orchestrator, verification rules, intake rules, dial guard |
| `apps/voice/app/api/` | REST and SSE endpoints (`/api/intake/parse`, `/api/hunts`, `/api/hunts/{id}/events`, `/healthz`) |
| `apps/voice/app/static/` | The web page: plain HTML, CSS and ES modules, no build step (GSAP is vendored in `vendor/`) |
| `apps/voice/app/workers/` | Call workers; `demo.py` replays the recorded shops |
| `apps/voice/app/telephony/` | Vobiz provider (the only place a real call request exists) |
| `playbooks/medicine_hunt/` | What the agent asks and says: config, prompts, fixed lines, intake lexicon |
| `data/` | Demo shops and scenarios, medicine catalog, allowlist format, golden test cases |
| `packages/contracts/` | `events.schema.json`, the single source of truth for events, and fixtures |
| `scripts/smoke.py` | End-to-end check of a running server |
| `Dockerfile`, `docker-compose.yml` | The one-command start |
| `PRODUCT.md`, `ARCHITECTURE.md`, `SECURITY.md`, `DESIGN_SYSTEM.md`, `IMPLEMENTATION_PLAN.md` | Product, design and safety documents |
| `docs/` | API contract, conversation design, decisions, testing, setup, demo script, launch checklist |
| `AGENTS.md`, `.agents/` | Rules and skills for coding agents |

## Team

ARmy ANts, Hyderabad: Eka Vardhan, Sindhu Ja Sai.

## License

MIT. See [LICENSE](LICENSE).
