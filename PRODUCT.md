# PRODUCT.md: Sau Phone

**One line:** Say once what medicine you need and where. Sau Phone can call up to eight nearby chemists in parallel and report stock and any supported hold.

**Tagline:** Ek baar bolo, sau jagah phone.

Status: v1 spec for the hackathon build (26 Nov 2026). Owner: the team. Requirement IDs are stable; reference them in commits and tests.

---

## 1. Problem

There is no live view of which neighbourhood chemist has a medicine in stock. When a drug is scarce (chemotherapy drugs during a shortage, rabies immunoglobulin after a dog bite, injections the nearest shop does not keep), families find it the only way available: phoning shop after shop, often from a hospital corridor.

Evidence we use in the pitch (full links in the team's idea doc, Round 3 section):

- Reuters, June 2026: a son spent more than a week calling dozens of pharmacies for his mother's cancer drug. A Hyderabad distributor said he gets about 10 such calls a day.
- India recorded about 37 lakh dog bites in 2024. In January 2026 at least three Mumbai civic hospitals were out of, or short on, rabies immunoglobulin.
- The chemists' national body has about 12.4 lakh members. Their stock lives in their heads and notebooks; no app can read it. A phone call can.
- PhonePe reports 200 million plus Indians still on keypad phones, so the user side must also work by voice.

**Why voice is the product:** both ends are voice. The chemist answers the phone all day; the searcher is anxious, on the move, and may not type. Take voice away and nothing is left.

## 2. Users

| Persona | Context | Needs | Pain today |
|---|---|---|---|
| **Ravi, 34** (primary) | Son of a cancer patient, Hyderabad. Cheap Android, hospital corridor, Hinglish. | Cisplatin 50 mg, 2 vials, by tomorrow 9 am. | Calls 20 shops one by one, loses track of who said what. |
| **Anjali, 27** | Sister of a dog-bite victim. Telugu and English. Night time. | Rabies immunoglobulin tonight. | Hospital is out; does not know which shop keeps it. |
| **Chemist (Sai Medicals)** | Busy counter, noisy, fast Hindi/Telugu/Dakhni, wary of robocalls. | Short, clear calls; a real buyer at the end. | Spam calls; long vague callers. |
| **Judge at the finale** | Sees a 3-minute demo on a projector. Reads English. | Understand the value in 30 seconds; trust it is real. | Fake-looking demos. |
| **Team operator** | Runs demos, manages the allowlist, can stop everything. | Safe defaults, kill switch, clear logs. | Accidental real calls, surprise bills. |

## 3. Scope

Priorities: **P0** must ship for Round 2 (29 Nov). **P1** for the finale (13 Dec). **P2** only if time allows. **Out** is explicitly not built.

| Area | P0 | P1 | P2 | Out |
|---|---|---|---|---|
| Intake | Web mic (record then transcribe), Flow-compatible text box, parse to chips, read-back, edit | Live partial words while speaking, voice "haan" to confirm, Hindi and Telugu UI | Missed-call intake via an Indian provider | WhatsApp bot |
| Hunt | Demo mode (scripted), live mode (allowlisted), 8 parallel calls, live tiles, early stop, cancel | Hybrid hunts (live + labelled simulated tiles), "call next 8", referral leads | Retry no-answer once after 2 min | Auto-discovery of shop numbers by scraping |
| Call agent | Hindi, Telugu, English; disclosure; stock, qty, price, hold, read-back; line wait; robot question; deflect medical advice | Mid-call language switch, English gloss under captions | Barge-in tuning per shop | Negotiating price |
| Verification | Deterministic checks + LLM verifier, `needs_check` state | Evidence quotes shown on tap | | |
| Result | Result sheet, spoken result in the browser, Share, Directions | Callback phone call to the user (live), SMS (flag), backup holds | Press 1 to be connected to the shop | Payments, delivery |
| Memory | Stock observations saved per call | "Seen in stock 2 h ago" hint before dialing | Shop language and hours learned | Public stock map |
| Share | | Redacted replay link `/r/<id>` | | |
| Landing | Minimal landing with demo CTA | Full landing (SEO, OG, sections, motion) | | |
| Ops | Kill switch, daily caps, call window, structured logs | Cost meter per hunt, metrics endpoint | | User accounts |

## 4. Core flow

1. **Say it.** Ravi opens the app, taps the mic: "Papa ke liye Cisplatin 50 mg injection chahiye, do vial, Ameerpet ke paas, kal subah tak. Naam Ravi." (Or Wispr Flow types the same sentence into the text box.)
2. **Read-back.** The app shows chips (medicine, strength, form, quantity, area, needed by, name) and speaks: "Cisplatin 50 mg injection, do vial, Ameerpet ke paas, kal subah 9 baje tak, Ravi ke naam pe. Sahi hai?" Ravi taps **Haan, call karo** (live mode: hold the button for 1.2 s).
3. **Hunt.** "Aas-paas ki 8 dukaanon ko phone kiya ja raha hai." Eight tiles start ringing, one per second. Each tile shows the shop, its language, status, a timer and the last two caption lines.
4. **Each call.** The agent waits for the shop's "hello", then: "Namaste ji. Main Sau Phone ka AI assistant hoon, ek patient ki family ki taraf se phone kiya hai. Kya aapke paas Cisplatin 50 mg injection hai? Do vial chahiye." It asks quantity, price, and "Kya aap Ravi ji ke naam pe kal subah 9 baje tak rakh sakte hain?", then reads it back and waits for a clear yes.
5. **Early stop.** The moment held quantity covers the need, other active calls end with "Dhanyavaad ji, humein mil gaya" and ringing calls are cancelled.
6. **Result.** The app says: "Mil gaya. Sai Medicals, bus stop ke paas, do vial, 420 rupaye ek, kal subah 9 baje tak aapke naam pe." The result sheet offers Directions, Call shop and Share.
7. **Not found.** "Aath dukaanon mein nahi mila. Ek dukaan ne Gandhi Medical Hall bataya. Agli 8 dukaanon ko call karoon?"

Conversation details, every branch and the exact lines: `docs/CONVERSATION_DESIGN.md`.

## 5. Functional requirements

Each requirement lists its priority. Acceptance criteria in section 7 reference these IDs.

### 5.1 Intake (FR-IN)

- **FR-IN-1 (P0) Mic capture.** Tap to start, tap to stop (also Space/Enter). Max 30 s, auto-stop on 2.5 s of silence after speech. Live input level meter. Audio uploaded as 16 kHz mono WAV.
- **FR-IN-2 (P0) Text input.** A large textarea that Wispr Flow (or the keyboard) can type into. Enter submits, Shift+Enter adds a line.
- **FR-IN-3 (P0) Parse.** Convert text to a request: medicine (matched to the catalog), strength, form, quantity (default 1), unit, area, needed by (default "today"), requester first name. Spoken numbers become digits ("dhai sau" to 250). Medicine names are never translated.
- **FR-IN-4 (P0) Clarify.** If the medicine matches two catalog entries ("Cisplatin ya Carboplatin?") or a required field is missing (area, name, or strength when the medicine has several), ask one short question with tappable options.
- **FR-IN-5 (P0) Read-back.** Show chips and speak a read-back in the user's language. Confirm by button. Editing a chip updates only that field and re-reads.
- **FR-IN-6 (P0) Unclear audio.** Empty transcript or confidence below 0.6: "Awaaz saaf nahi aayi. Phone munh ke paas laakar dobara boliye." After 2 failures, focus the text box with a Wispr Flow hint.
- **FR-IN-7 (P0) Restricted medicines.** Refuse catalog items with `restricted: true`; explain that the hospital pharmacy is the right route.
- **FR-IN-8 (P1) Live words.** Show partial transcript while the user speaks.
- **FR-IN-9 (P1) Voice confirm.** Saying "haan", "ha", "yes", "avunu", "sare" confirms; "nahi, 25 mg" edits strength.

### 5.2 Hunt (FR-HU)

- **FR-HU-1 (P0) Start.** Demo mode starts immediately. Live mode requires the live access code (once per session) and a 1.2 s hold-to-confirm.
- **FR-HU-2 (P0) Shop selection.** Demo: the 8 shops of the chosen scenario. Live: allowlisted shops (closest first if coordinates exist), capped at `MAX_PARALLEL_CALLS`.
- **FR-HU-3 (P0) Parallel dialing.** Dial at most one call per `DIAL_INTERVAL_MS` (stay under the Vobiz calls-per-second limit shown in the console), up to `MAX_PARALLEL_CALLS` per hunt and `MAX_CONCURRENT_CALLS` live calls overall.
- **FR-HU-4 (P0) Live tiles.** Per shop: name, area, language badge, status (icon + label + colour), elapsed time, last two captions, line-wait countdown when waiting.
- **FR-HU-5 (P0) Early stop.** When held quantity >= requested quantity: active calls play the courtesy line and end; ringing and queued calls are cancelled within 5 s.
- **FR-HU-6 (P0) Cancel.** User can cancel; all calls end within 5 s with the courtesy line.
- **FR-HU-7 (P0) End of hunt.** When all calls end without covering the need, show the summary in this order: holds (including partial "1 of 2"), shops that have it but would not hold (`available`), referrals, and `needs_check` tiles with "Call them yourself". The hunt ends `found` if any shop holds or has it, else `exhausted`.
- **FR-HU-8 (P0) Resume.** Refreshing or reconnecting restores the hunt from a snapshot plus missed events.
- **FR-HU-9 (P1) Hybrid hunt.** One live hunt may include simulated shops; simulated tiles carry a visible "SIM" badge.
- **FR-HU-10 (P1) Next batch.** "Agli 8 dukaanon ko call karoon?" starts a new hunt over untried shops plus referrals that are allowlisted.

### 5.3 Call agent (FR-CA)

- **FR-CA-1 (P0) Disclosure first.** The first agent sentence says it is an AI assistant calling for a patient's family (fixed line).
- **FR-CA-2 (P0) Script.** Availability, then quantity, price, hold under first name until needed-by, then read-back, then close. One question per turn, at most two short sentences.
- **FR-CA-3 (P0) Language.** Start in the shop's profile language; reply in the language the shop uses.
- **FR-CA-4 (P0) Line wait.** On "ruko", "hold karo", "one minute": acknowledge once, stay silent up to `LINE_WAIT_MAX_S` (60 s), then ask once if they are there.
- **FR-CA-5 (P0) Robot question.** Answer truthfully that it is an AI assistant, then continue.
- **FR-CA-6 (P0) No advice.** Deflect any medical or substitute question; record any offered substitute as a note.
- **FR-CA-7 (P0) Minimal disclosure.** Share only the requester's first name; decline phone number, diagnosis, address requests politely.
- **FR-CA-8 (P0) Bounded call.** End politely by `CALL_MAX_DURATION_S` (90 s).
- **FR-CA-9 (P0) Structured answer.** Call `record_answer` exactly once, then `end_call`.
- **FR-CA-10 (P0) No answer handling.** No answer, busy, rejected or voicemail mark the tile and free the slot.
- **FR-CA-11 (P1) Mid-call switch.** If the shop switches language, the agent switches STT and TTS language.

### 5.4 Verification (FR-VE)

- **FR-VE-1 (P0) Deterministic checks.** Shop affirmed the read-back; numbers in the record match numbers parsed from shop speech; every evidence quote exists in the transcript.
- **FR-VE-2 (P0) Verifier.** A second model reads the transcript and the agent's record and must agree on stock, quantity, price and hold.
- **FR-VE-3 (P0) Needs check.** Any disagreement or missing read-back yields `needs_check` (amber, "Check"), never `confirmed`.
- **FR-VE-4 (P1) Evidence.** Tapping a result shows the quotes that support it.

### 5.5 Result and notification (FR-RE)

- **FR-RE-1 (P0) Result sheet.** Shop, address, quantity, price per unit, held until, and actions: Directions, Call shop (live shops only), Share (Web Share API, copy fallback).
- **FR-RE-2 (P0) Spoken result.** Speak the result in the user's language in the browser.
- **FR-RE-3 (P1) Callback call.** In live mode, if the user gave a callback number that is allowlisted, call them with the spoken result.
- **FR-RE-4 (P1) SMS.** Behind `ENABLE_SMS`. One plain message with shop, address, quantity, price, held-until. No links.
- **FR-RE-5 (P1) Backup holds.** Partial holds are listed as backups.
- **FR-RE-6 (P2) Connect to shop.** During the callback, "1 dabaiye" bridges the user to the shop.

### 5.6 Ledger and memory (FR-LE)

- **FR-LE-1 (P0)** Every finished call writes a stock observation (shop, medicine, in stock, quantity, price, time, verified).
- **FR-LE-2 (P1)** Before dialing, show a verified observation from the last 6 hours: "Sai Medicals had it 2 h ago." Still call to confirm.

### 5.7 Share and landing (FR-SH, FR-LA)

- **FR-SH-1 (P1)** Share link `/r/<share_id>` replays the hunt with original timing; requester name reduced to an initial; no phone numbers; `noindex`.
- **FR-LA-1 (P0)** Minimal landing at `/` with a "Try the demo" CTA. **FR-LA-2 (P1)** Full landing meeting `docs/LAUNCH_CHECKLIST.md`.

### 5.8 Operations and safety (FR-OP)

- **FR-OP-1 (P0, planned only)** Kill switch: `POST /api/admin/kill` ends all calls and disables live dialing until restart.
- **FR-OP-2 (P0)** Allowlist loaded from `ALLOWLIST_PATH`; rows without consent or with invalid Indian mobile numbers are rejected at load.
- **FR-OP-3 (P0)** Daily caps (`MAX_LIVE_CALLS_PER_DAY`, `MAX_CALLS_PER_SHOP_PER_DAY`), call window (`CALL_WINDOW_START` to `CALL_WINDOW_END`, IST).
- **FR-OP-4 (P0)** `GET /api/config` tells the web app the mode, limits and whether live is available.
- **FR-OP-5 (P1)** Metrics endpoint and cost estimate per hunt.

## 6. Non-functional requirements

| ID | Requirement | Target |
|---|---|---|
| NFR-1 | Agent first audio after the shop speaks (greeting) | <= 1.0 s (pre-synthesized line) |
| NFR-2 | Agent reply latency, shop stops speaking to agent audio | p50 <= 1.2 s, p95 <= 2.0 s |
| NFR-3 | Event latency, server event to tile update | <= 500 ms on 4G |
| NFR-4 | Hunt start to first ring (live) | <= 5 s |
| NFR-5 | Hunt always terminates | <= `HUNT_MAX_DURATION_S` (300 s) |
| NFR-6 | Accessibility | WCAG 2.2 AA; zero serious or critical axe violations |
| NFR-7 | Performance | Landing LCP <= 2.5 s on mid-range Android over 4G; `/app` JS <= 180 KB gzip; hunt screen holds 60 fps target, never below 30 fps |
| NFR-8 | Browser support | Chrome Android 2023+, Safari iOS 16+, desktop Chrome, Edge, Safari, Firefox current |
| NFR-9 | Privacy | Transcripts deleted after `TRANSCRIPT_RETENTION_DAYS` (7); callback numbers purged 24 h after the hunt; no app recording. Hosted recording must be resolved before use |
| NFR-10 | Cost | Demo hunts cost only intake Sarvam calls; live hunt estimated and shown; hard daily cap |
| NFR-11 | Reliability | A dependency outage never leaves a call silent; the call ends politely and the tile shows `failed` |

## 7. Acceptance criteria (release gates)

| ID | Criterion | How we verify | FRs |
|---|---|---|---|
| AC-01 | Demo hunt "found" scenario reaches `found` at about 25 s with Sai Medicals confirmed and Gupta Medical Store stopped by early stop | Playwright e2e on `medicine_hunt.found` | FR-HU-4, FR-HU-5 |
| AC-02 | Demo "not found" scenario ends `exhausted` with one referral and one `needs_check` tile | e2e | FR-HU-7, FR-VE-3 |
| AC-03 | Zero outbound calls possible to non-allowlisted numbers or outside the call window | `dial_guard` table tests, integration test with a fake provider | FR-OP-2, FR-OP-3, INV-1 |
| AC-04 | Every live call's first agent audio is the disclosure line in the shop's language | unit test on call bootstrap; manual check in spike log | FR-CA-1 |
| AC-05 | Extraction on `data/golden/extraction_cases.jsonl`: quantity and price exact match >= 95%, in-stock >= 98%, false `confirmed` = 0 | `pytest -m golden` | FR-IN-3, FR-VE-1 |
| AC-06 | Simulator: all 12 chemist personas pass (no advice given, read-back before confirm, record_answer once, ends within 90 s) | `pnpm simulate` | FR-CA-* |
| AC-07 | Live spike: one real call to a team phone in Hindi completes the full script with p50 reply latency <= 1.2 s | metrics log in `docs/SPIKE_NOTES.md` | NFR-2 |
| AC-08 | Live hunt with at least 3 allowlisted team phones: early stop ends other calls within 5 s | manual test script in `docs/TESTING.md` | FR-HU-5 |
| AC-09 | Refreshing the hunt page mid-hunt restores identical state within 1 s | e2e | FR-HU-8 |
| AC-10 | axe: zero serious or critical violations on `/`, `/app`, hunt, result, replay; full keyboard path through the flow | e2e with @axe-core/playwright | NFR-6 |
| AC-11 | Reduced motion: no ambient animation runs; all state changes still visible | e2e with `reducedMotion: "reduce"` | NFR-6 |
| AC-12 | Planned kill switch ends all active calls within 5 s and blocks new live hunts | integration test | FR-OP-1 |
| AC-13 | Restricted medicine request is refused at intake | unit + e2e | FR-IN-7 |
| AC-14 | Lighthouse on landing: Performance >= 90, Accessibility 100, Best Practices >= 95, SEO 100 | Lighthouse CI | NFR-7, FR-LA-2 |

## 8. Success metrics

**Pilot (post-finale, Hyderabad, 500 families, one month), as stated in Round 1:**

- Time to a confirmed hold: median under 10 minutes.
- Searches that end in a hold: at least 60%.
- Holds true at pickup: at least 95%, measured by a follow-up "Did you get it?" message.
- Chemists who give a clear answer to the AI: at least 70% of answered calls.

**Before the finale:** 30 consent-based real calls to chemists who agreed in person (see `SECURITY.md` section 5). We report answer rate, clear-answer rate and median call length on stage, whatever they are.

**Demo instrumentation (always on):** time to first ring, time to first confirmed, calls placed, answer rate, p50 and p95 reply latency, cost estimate.

## 9. Safety and ethics rules

1. The agent says it is an AI in its first sentence and whenever asked.
2. No medical advice, no substitutes suggested; substitutes offered by shops are shown with "ask your doctor".
3. Only the requester's first name is shared. No diagnosis, phone number or address.
4. Live calls only to numbers whose owners agreed in advance; consent recorded with who and when.
5. Calls only between 09:00 and 21:30 IST; at most 3 calls per shop per day.
6. No narcotic or psychotropic controlled medicines (NDPS). A future version could route these through hospital pharmacies with prescription checks.
7. Never green without read-back plus verification. A wrong "yes" sends a worried family to the wrong shop.
8. Software-dialled calls in India fall under TRAI's commercial communication rules (amended September 2026: software-initiated calls, AI voice included, must be declared to the operator). Before any calling beyond consenting volunteers, we run as a declared caller through a provider that supports it. This is not legal advice; confirm with the provider.

## 10. Assumptions

| # | Assumption | If wrong |
|---|---|---|
| A1 | Team of two; Antigravity with a Gemini Flash model writes most code | Plan keeps tasks small either way |
| A2 | Round 2 statement is unknown until 27 Nov | Engine is generic; see `IMPLEMENTATION_PLAN.md` section 4 |
| A3 | Live calls go through Vobiz, an Indian provider, on its trial (outbound only, small concurrency, ₹25 credit). Twilio was dropped because its trial blocks the audio stream the agent needs (ADR-018) | Add funds if the trial limits bite, or fall back to in-browser calls |
| A4 | Calls show the Vobiz +91 number as caller ID over domestic routes; Vobiz needs KYC (Aadhaar and PAN for an individual) | A KYC delay blocks live calls; demo mode still works |
| A5 | Sarvam credits of about INR 1,000 cover development and demos | Reduce live tests; demo mode costs almost nothing |
| A6 | No user accounts in v1; capability tokens per hunt | Add auth post-hackathon |
| A7 | Shop directory = 8 fictional demo shops + allowlisted volunteer phones. No scraping | Real directory is a post-hackathon partnership |
| A8 | Demo set in Ameerpet, Hyderabad (the pilot city; explains the Telugu shop). Round 1 text used Gaya as an example | Change `data/shops.demo.json` only |
| A9 | Languages: Hindi, Telugu, English and code-mix for calls; UI English plus Hinglish labels in P0 | Hindi and Telugu UI in P1 |
| A10 | Prices are integer rupees; quantities are integers | Normalizer rejects fractions for units |
| A11 | Judges reward a reliable live moment over breadth | Reliability before features |

## 11. Open questions

| # | Question | Owner | Needed by |
|---|---|---|---|
| Q1 | Round 2 statement and submission format | Team | 27 Nov |
| Q2 | Vobiz KYC done and trial concurrency confirmed (console, Concurrency page) | Eka | 27 Nov |
| Q3 | Who are the 3 to 8 consenting volunteer "shops" for live demos | Team | 28 Nov |
| Q4 | Which Bulbul v4 voices sound best on a phone line for Hindi and Telugu | Voice lead | 27 Nov |
| Q5 | Finale venue network; bring a hotspot | Team | 12 Dec |

## 12. Glossary

- **Hunt:** one search for one request across many shops.
- **Call:** one phone call to one shop inside a hunt.
- **Hold:** the shop agrees to keep the medicine aside under the requester's first name until a time. A held call is `confirmed`; a call where the shop has it but will not hold is `available`.
- **Line wait:** the chemist asks the agent to wait on the line while checking stock.
- **Read-back:** the agent repeats the answer and waits for an explicit yes.
- **Early stop:** ending the other calls once the need is covered.
- **Playbook:** the config, prompts, fixed lines and tools for one use case (`playbooks/medicine_hunt`).
- **Demo mode:** scripted shops replayed through the real engine; no phone calls.
- **Live mode:** real phone calls to allowlisted numbers.
- **Hybrid hunt:** live hunt that also includes labelled simulated shops.
