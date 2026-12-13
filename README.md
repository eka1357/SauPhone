# Sau Phone

**Ek baar bolo, sau jagah phone.** Say which medicine you need and where. Sau Phone can call up to eight nearby chemists in parallel and report stock, price and any supported hold.

Built by team **ARmy ANts** (Hyderabad) for the Scaler x Wispr Flow "India Runs on Voice" hackathon: Round 2, Build for Bharat, and the in-person finale on 13 Dec 2026 in Bengaluru.

**[Round 2 demo video](https://youtu.be/JM8_YkjWP_A) and [November pitch deck](docs/pitch-deck/Sau-Phone-Pitch-Deck.pdf).** The video shows one real call to our own phone and the keyless demo. The original estimates and targets are historical.

![Simulated parallel calls to eight shops](docs/img/02-hunt.png)

## New for the finale

- **Every result is checked against the request.** If a shop's read-back names a different medicine or strength, or a price basis that conflicts ("total" against "each"), that shop stays amber for a person to check. A hold is shown only when it was actually said on the call. This layer can only downgrade a result, never upgrade it (`apps/voice/app/core/request_binding.py`, `apps/voice/tests/unit/test_request_binding.py`).
- **Requested vs heard.** The evidence view lines up what the family asked for against what the shop confirmed: medicine, strength, quantity, price and hold, each marked Matched, Different or Not said.
- **A clearer, projector-ready look.** Warm background, a dark call-board header, colour-coded call states, and unmistakable REAL CALL and SIMULATED badges. Layout and behaviour are unchanged.
- **Claims checked by an outside review.** Concurrency, audio storage and field results now say exactly what the code and our logs support.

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
3. **Up to eight shops in parallel.** Nearby searches default to three concurrent calls, with 1.1 seconds between starts. The demo shows scripted conversations. Hosted Sarvam notes arrive after hang-up.
4. **Early stop.** When the need is covered, new attempts stop. Already submitted Sarvam calls can finish on their own.
5. **Result.** "Mil gaya. Sai Medicals, bus stop ke paas, do vial, 420 rupaye ek, kal subah 9 baje tak aapke naam pe." Shown and, if you like, spoken aloud.

| Ask | The result |
|---|---|
| ![Ask in your own words: speak, type or dictate with Wispr Flow](docs/img/01-ask.png) | ![Proof for Sai Medicals: requested vs heard, the read-back and the shop's yes (demo mode)](docs/img/03-result.png) |

Handy links while testing: `/?demo=found&speed=4` runs the whole found scenario by itself at 4x, `/?demo=not_found` runs the one where no shop has the medicine, and "Copy replay link" on a finished hunt gives a link that replays it (your name is cut to an initial).

Open `/?demo=provider_down` to show the fallback when calls cannot start. This keyless demo skips voice intake, simulates eight rejected placements and lists the shops. Simulated shops have no phone links. A real nearby search offers a tap-to-call button for each public business listing.

On a found result, **Share on WhatsApp** opens a draft containing the medicine, reported amount, shop, area, quoted price and hold status. Demo drafts are labelled. Phone numbers and the family member's name are omitted. **Directions** searches Google Maps for the real shop and area. Neither link is opened automatically. With **Speak answers aloud** enabled, the browser reads the result and reminds you to call before you go.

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

The table breaks down 13 documented pharmacy attempts. The hybrid example is separate. No shop names or numbers are published.

On 9 Dec the app's nearby ledger also records 21 distinct pharmacy numbers dialled across 3 searches (counts only). The team supplied that aggregate. The two counts may overlap.

No false positives so far, and no verified positive from a real pharmacy yet. This describes field reports only. With no verified positive, field precision is unknown.

| Run | Real pharmacies called | Outcomes (counts) |
|---|---:|---|
| Hybrid stage demo | 0 | One real call to our own phone. A teammate played the shop and confirmed the read-back. Seven tiles were simulated. |
| Ameerpet, Hyderabad (`nearby-live`) | 8 | 2 no stock (including 1 referral to another chemist), 5 no answer, 1 needs check |
| Tirupati (`nearby-live`) | 5 | 2 no stock, 1 busy, 1 declined (added to do-not-call list), 1 no consent (call stopped) |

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

Demo workers replay scripts. Live workers use Vobiz with Pipecat or hosted Sarvam. Both pass the original request and transcript evidence through the same checks.

## Safety rules the code enforces

| Rule | Where it is enforced and tested |
|---|---|
| **INV-1 Dial guard.** No real call unless the app is in live mode, live dialing is switched on, the number is on a consent allowlist (nearby-live: not on the do-not-call list, and consent is asked at the start of the call), it is inside the call window and under the daily caps. | `app/core/dial_guard.py`, `app/services/nearby.py`, `tests/unit/test_dial_guard.py`, `tests/unit/test_nearby_live.py`, `tests/integration/test_no_unguarded_dial.py` |
| **INV-2 AI disclosure.** Vobiz uses a fixed line. Confirm the hosted agent's opening before use. | `playbooks/medicine_hunt/lines.yaml`, `docs/SARVAM_AGENT.md` |
| **INV-3 Never green without proof.** Green confirms stock. A hold requires separate spoken support. Explicit drug, strength or price-basis conflicts require review. | `app/core/verify_rules.py`, `app/core/request_binding.py`, `tests/unit/test_request_binding.py` |
| **INV-4 Bounded.** Parallel calls, call length and hunt length are capped. | `app/core/orchestrator.py` |
| **INV-5 Privacy.** The app requests a first name and stores no audio. Hosted Sarvam records connected calls by default. Confirm this setting before live use. | [Recording policy](SECURITY.md), `app/services/logging.py` |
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

On the finale build (13 Dec 2026): 874 Python tests and 22 Node tests pass, along with Ruff, mypy and the keyless smoke test.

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
MAX_CONCURRENT_CALLS=3            # default, up to eight nearby, with staggered starts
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

Nearby discovery can return shops outside the allowlist. Before any live use, confirm provider requirements, recording settings and permission to dial. Asking permission on the call is a separate step.

- **Opening.** The Vobiz pipeline uses the AI disclosure and permission question in `playbooks/medicine_hunt/lines.yaml`. The hosted agent uses an independently configured opening. Hosted results require explicit consent in the returned fields.
- **No, busy, later or "don't call".** The agent says sorry and hangs up. The tile shows **Declined**, and the number goes on the persistent do-not-call list. It is never called again.
- **Silence or an unclear reply twice.** The agent says goodbye. The tile shows **No consent**.
- **An automated line** (no human speech within 8 seconds, or "press 1" menus). The call ends at once. The tile shows **Automated line**.
- **Only after a clear yes** does the agent ask about stock, quantity and price. With `ALLOW_HOLDS=false` it never asks for a hold. The result is "Available at <shop>, <price>", with the shop's own public number and "Call the shop to reserve".
- **Never green without proof (INV-3).** "Available" needs the shop's yes to a read-back whose numbers match what was recorded, plus a price. Live calls use deterministic checks on the transcript, with no LLM verifier. Anything less is "Needs a check".
- **Nearby limits.** One attempt per number per IST day. Default window 09:00 to 21:30 IST. Default five searches daily. Nearby requires a live access code. Sarvam calls already submitted can continue.
- **Privacy.** The app stores no audio. [Hosted Sarvam records connected calls by default](https://docs.sarvam.ai/voice-agents/monitor/call-recordings). Confirm recording settings before any live use. Finished live hunts are eligible for memory cleanup after 24 hours. Shared replays omit quotes and contact numbers.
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

Check current provider pricing before budgeting. The November deck contains historical assumptions.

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

ARmy ANts, Hyderabad: Eka Vardhan, Sindhuja Sai.

## License

MIT. See [LICENSE](LICENSE).
