# Sau Phone

**Ek baar bolo, sau jagah phone.** Say once which medicine you need and where. Sau Phone phones the chemists near you at the same time, in Hindi, Telugu or English, and tells you who has it and at what price (and asks for a hold when holds are enabled).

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

Then open <http://127.0.0.1:8000>. Tap the first example ("Cisplatin 50 mg · 2 vials"), then **Yes, start calling the shops**. Eight shops light up, the captions stream in, and about half a minute later you get the result.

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
| Verification: a shop is `confirmed` or `available` only after it affirms a read-back and deterministic checks pass | Real (`verify_rules.py`, `transcript_evidence.py`), tested. Live calls use deterministic checks on the transcript (read-back affirmation and number matching), with no LLM verifier. |
| Live updates to the page over Server-Sent Events, replay and share links | Real. The event contract is `packages/contracts/events.schema.json`. |
| Shop calls in the demo | Simulated. Two recorded searches (Cisplatin found, rabies immunoglobulin not found) are replayed through the engine. Other medicines parse correctly but cannot start a demo hunt, and the page says so. |
| Voice in and out in the browser | Browser speech (Chrome or Edge work best). Typing and Wispr Flow always work. |
| Real phone calls (Vobiz) | Provider, dial guard, signed callbacks and a supervised dial test are built and tested, and were used for the real calls on 29 and 30 Nov 2026. Switched off in the image. |
| Speech pipeline for a live shop conversation (Sarvam speech-to-text, LLM, text-to-speech over Pipecat, plus hosted Sarvam Voice Agents) | Built (M1.2, M1.2b, nearby-live, ADR-021). First real call on 29 Nov 2026, to our own phone: a full Hindi conversation with the AI disclosure first, the language model's first token in 0.24 to 0.59 s per turn, the answers saved as data, and a clean hang-up. In hybrid live mode (1 real call + 7 simulated tiles), the real call completed the Hindi read-back, received a verified yes, turned green with verbatim transcript proof, and early-stopped the other calls. Live calls use deterministic verification checks, with no LLM verifier. Switched off in the image. |

## Field results

Counts only (no shop names or phone numbers are published). Live calls use deterministic checks on the transcript (read-back affirmation and number match), with no LLM verifier.

| Run | Real pharmacies called | Outcomes (counts) | False greens |
|---|---:|---|---:|
| Hybrid stage demo (1 real call to our own phone + 7 simulated shops) | 0 (a teammate plays the shop) | The real call confirmed with verified read-back proof; the simulated shops stopped early | 0 |
| Ameerpet, Hyderabad (`nearby-live`) | 8 | 2 no stock (including 1 referral to another chemist), 5 no answer, 1 needs check | 0 |
| Tirupati (`nearby-live`) | 5 | 2 no stock, 1 busy, 1 declined (added to do-not-call list), 1 no consent (call stopped) | 0 |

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
| **INV-1 Dial guard.** No real call unless the app is in live mode, live dialing is switched on, the number is on a consent allowlist (nearby-live: not on the do-not-call list, and consent is asked at the start of the call), it is inside the call window and under the daily caps. | `app/core/dial_guard.py`, `app/services/nearby.py`, `tests/unit/test_dial_guard.py`, `tests/unit/test_nearby_live.py`, `tests/integration/test_no_unguarded_dial.py` |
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

Off in the Docker image on purpose. The pieces that exist: the Vobiz provider (`app/telephony/vobiz_provider.py`), the dial guard, signed webhook callbacks (`app/api/vobiz_webhooks.py`), the live Pipecat and Sarvam conversation pipeline (`app/voice/pipeline.py`, wired to `WS /vobiz/media`), the hosted Sarvam Voice Agents backend (`app/telephony/sarvam_va_provider.py`, ADR-021), and `app/tools/dial_test.py` for one supervised test call to your own allowlisted number. Real calls need `APP_MODE=live`, `LIVE_DIAL_ENABLED=true`, Vobiz credentials (or Sarvam Voice Agent credentials when `CALL_BACKEND=sarvam`), `SARVAM_API_KEY`, a Bulbul v4-flash voice for the call language (`SARVAM_TTS_VOICE_HI`, `SARVAM_TTS_VOICE_TE`, or `SARVAM_TTS_VOICE`), a public `PUBLIC_BASE_URL` and consenting numbers in `data/allowlist.csv` (gitignored; format in `data/allowlist.example.csv`). Read [SECURITY.md](SECURITY.md) and [docs/SETUP_ACCOUNTS.md](docs/SETUP_ACCOUNTS.md) first. The first real test call (29 Nov 2026, to our own phone) ran the whole conversation end to end. In hybrid live mode (`LIVE_SHOP_ID` set to an allowlisted volunteer), one tile is a real call labelled REAL CALL while the other seven stay labelled simulations; the real call completed the read-back, received a verified yes, turned green with verbatim transcript proof, and early-stopped the other calls. Live calls use deterministic verification checks on the transcript, with no LLM verifier.

Set `LIVE_ACCESS_CODE` in `.env` whenever the tunnel is running, and open the page with `?code=<LIVE_ACCESS_CODE>` so only your browser can start a live hunt.

## Finale run book

Three modes, one codebase. All three need nothing but a `.env` change and a restart. Never commit `.env`.

**1. Demo (keyless, the default).** No `.env` at all, or `APP_MODE=demo`:

```bash
docker compose up --build        # open http://localhost:8000
```

**2. Hybrid (1 real call to our own allowlisted phone + 7 simulated tiles).** In `.env`:

```bash
APP_MODE=live
LIVE_DIAL_ENABLED=true
LIVE_NEARBY=false
LIVE_SHOP_ID=vol-01               # a row in data/allowlist.csv (gitignored) with recorded consent
LIVE_ACCESS_CODE=<long random code>
PUBLIC_BASE_URL=https://<tunnel>.trycloudflare.com
VOBIZ_AUTH_ID=... VOBIZ_AUTH_TOKEN=... VOBIZ_FROM_NUMBER=+91...
SARVAM_API_KEY=... SARVAM_TTS_VOICE_HI=... SARVAM_TTS_VOICE_TE=...
APP_SECRET=...
```

**3. nearby-live (up to 8 real pharmacies near the user, each asked for permission first).** Same as hybrid, plus:

```bash
LIVE_NEARBY=true                  # takes precedence over LIVE_SHOP_ID
GOOGLE_MAPS_API_KEY=...           # Places API (New). Empty: OpenStreetMap is used instead
NEARBY_RADIUS_M=2000
ALLOW_HOLDS=false                 # the AI never asks for a hold; the family calls the shop to reserve
NEARBY_MAX_HUNTS_PER_DAY=5
MAX_CONCURRENT_CALLS=8            # nearby-live never runs more than 8 at once; set 8 to call all together
SARVAM_TTS_VOICE_KN=...           # optional: Karnataka shops are called in English without it
```

Steps on the day:

1. Start the voice service bound to loopback (`127.0.0.1` so the tunnel is the only way in): `uv run --project apps/voice uvicorn app.main:create_app --factory --port 8000` (or `docker compose up --build`).
2. Start the Cloudflare tunnel to loopback (`localhost` can return 502 on Windows IPv6): `cloudflared tunnel --url http://127.0.0.1:8000`. Copy the `https://<name>.trycloudflare.com` address into `PUBLIC_BASE_URL` in `.env`, then restart the server so callbacks reach it.
3. Check `GET /readyz` and `GET /api/config`: `live_mode` must say `hybrid` (or `nearby`), and `live_reasons` must be empty.
4. Open the stage URL with the access code: `https://<name>.trycloudflare.com/?code=<LIVE_ACCESS_CODE>`. Without the code, live hunts are refused (403). In stage mode (`?code=` or any live mode), **Speak answers aloud** defaults on and stays on while dictating with Wispr Flow, and `#utterance` is autofocused on load.
5. For `nearby-live`, the badge reads `LIVE: NEARBY SHOPS`. Press **Use my location** (above the composer box; the browser asks first), or say or type the area. Your location wins over an area named in the request; if they are different places, the page shows both and asks which to use.
6. After **Yes, find the shops to call**, the page lists the shops (name, area, distance, last 4 digits of the number). Nothing is dialled until you press **Call these N shops**. Afterwards, **Call more shops nearby?** appears only if nearby shops remain that were not called today.
7. **10-second stage fallback (never dials):** if a live call does not ring within 10 seconds or venue Wi-Fi stalls, open `/?demo=found&speed=2` (same host or `http://127.0.0.1:8000/?demo=found&speed=2`). The `?demo=<scenario>` shortcut always creates a `mode="demo"` hunt with zero live dialing and switches the top badge and honesty banner to `DEMO MODE` even on a live/hybrid host. A saved replay (`/?replay=<share_id>`) always labels both the badge and banner `REPLAY`.
8. Stopping a live run: press **Stop all calls** on the hunt page (Vobiz: ends connected and ringing calls) or **Stop new calls** (Sarvam: prevents further dials; Sarvam cannot end an already-connected call, so active calls finish on their own). To halt the service immediately, press Ctrl+C on the server (or `docker compose down`).
9. Switch back to demo: set `APP_MODE=demo` (or delete `.env`), restart, and close the tunnel.

**Call backend: Vobiz (default) or Sarvam Voice Agents.** Hybrid and nearby-live can place their real calls through the hosted Sarvam agent "Sau Phone shop caller" instead of our own Vobiz pipeline ([docs/SARVAM_AGENT.md](docs/SARVAM_AGENT.md), ADR-021). Use `CALL_BACKEND=vobiz` when you want live streaming captions and real mid-call early stop on stage; use `CALL_BACKEND=sarvam` for the hosted Sarvam agent:

```bash
CALL_BACKEND=sarvam               # vobiz (default) switches back
SARVAM_VA_API_KEY=... SARVAM_VA_ORG_ID=... SARVAM_VA_WORKSPACE_ID=...
SARVAM_VA_APP_ID=... SARVAM_VA_APP_VERSION=... SARVAM_VA_CONNECTION_ID=... SARVAM_VA_AGENT_NUMBER=+91...
```

Vobiz and `SARVAM_TTS_VOICE_*` are not needed then. Steps:

1. Start the tunnel: `cloudflared tunnel --url http://127.0.0.1:8000`, and set `PUBLIC_BASE_URL` to the `https://<name>.trycloudflare.com` address. Sarvam posts each call's result to `PUBLIC_BASE_URL/sarvam/webhook`, so it must be reachable from the internet (check with `curl -X POST $PUBLIC_BASE_URL/sarvam/webhook -d '{}'`: a `403` means it is reachable).
2. Restart the voice service and check `GET /api/config`: `call_backend` is `sarvam` and `live_reasons` is empty.
3. Open `https://<name>.trycloudflare.com/?code=<LIVE_ACCESS_CODE>`. Real tiles say `Call placed · mm:ss · notes appear when the call ends`, then `Result received` in neutral ink once the webhook lands; click **View evidence** for the server-verified read-back and transcript.
4. Sarvam has no API to end a call: the cancel button says **Stop new calls**; when one shop has the medicine, no new calls go out, while already-connected calls finish on their own.

Calls only go out between 09:00 and 21:30 IST. Do-not-call numbers, daily counts and the 24 h map cache live in `NEARBY_STATE_DIR` (default `data/runtime/`, gitignored) and survive restarts.

## Consent and safety

nearby-live phones real shops that never signed up, so consent is asked on every call and cannot be switched off:

- **Fixed opening.** The first sentence is a fixed line from `playbooks/medicine_hunt/lines.yaml`: it says this is an AI assistant calling for a patient's family and asks for 30 seconds. The shop cannot talk over it, and nothing the shop says reaches the language model until a clear yes.
- **No, busy, later or "don't call".** The agent says sorry and hangs up. The tile shows **Declined**, and the number goes on the persistent do-not-call list. It is never called again.
- **Silence or an unclear reply twice.** The agent says goodbye. The tile shows **No consent**.
- **An automated line** (no human speech within 8 seconds, or "press 1" menus). The call ends at once. The tile shows **Automated line**.
- **Only after a clear yes** does the agent ask about stock, quantity and price. With `ALLOW_HOLDS=false` it never asks for a hold. The result is "Available at <shop>, <price>", with the shop's own public number and "Call the shop to reserve".
- **Never green without proof (INV-3).** "Available" needs the shop's yes to a read-back whose numbers match what was recorded, plus a price. Live calls use deterministic checks on the transcript, with no LLM verifier. Anything less is "Needs a check".
- **Limits, stored on disk.** At most 1 call per number per day, 09:00 to 21:30 IST only, at most 8 calls at once, `NEARBY_MAX_HUNTS_PER_DAY` searches a day (default 5), and `LIVE_ACCESS_CODE` is required. When one shop has the medicine, the other calls say goodbye and hang up.
- **Privacy.** Shops hear only the first name. No call audio is stored. Transcripts stay in memory only and are deleted after 24 hours. Logs show only the last 4 digits of a phone number. Shared replays drop shop phone numbers.
- **Which shops.** Pharmacies come from Google Places Nearby Search (or OpenStreetMap without a key). Toll-free numbers, landlines from another STD area and chain call-centre lines are skipped. Shops that are open now come first, then independent shops before chains, then the nearest.
- **Language.** Telugu in Andhra Pradesh and Telangana, Kannada in Karnataka, Hindi elsewhere. English is always available. The agent switches if the shop replies in another language.

Design notes: [docs/DECISIONS.md](docs/DECISIONS.md) ADR-020. Threats and rules: [SECURITY.md](SECURITY.md).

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
