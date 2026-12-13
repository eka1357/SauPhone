# API_CONTRACT.md

The contract between `apps/web` and `apps/voice`. The machine-readable source of truth for events is `packages/contracts/events.schema.json`; this document explains it and covers REST. If they disagree, the schema wins and this file must be fixed in the same change.

Base URL: `NEXT_PUBLIC_VOICE_API_URL` (local `http://localhost:8000`). All JSON is UTF-8. Times are RFC 3339 with offset (UTC from the server, `+05:30` for user-facing "held until").

## 1. Conventions

- **Errors** use `application/problem+json`:

```json
{
  "type": "urn:sau-phone:problem:live_unavailable",
  "code": "live_unavailable",
  "title": "Live calling is unavailable",
  "status": 503,
  "detail": "The phone provider is not reachable. Try the demo instead."
}
```

- **Error codes** (stable; the web maps them to copy in `content/*.ts`): `invalid_request` 400, `audio_invalid` 400, `audio_too_long` 413, `unauthorized` 401, `live_code_invalid` 403, `not_found` 404, `idempotency_conflict` 409, `restricted_medicine` 422, `outside_call_window` 423, `rate_limited` 429 (with `Retry-After`), `stt_unavailable` 503, `llm_unavailable` 503, `tts_unavailable` 503, `live_unavailable` 503, `internal` 500.
- **Auth:** hunt endpoints take `token` (the `view_token`) as a query parameter because EventSource cannot send headers. Admin endpoints take `Authorization: Bearer <ADMIN_TOKEN>`. Live hunt creation takes `X-Live-Code: <LIVE_ACCESS_CODE>`.
- **CORS:** only `WEB_ORIGIN`. Methods `GET, POST`. Headers `Content-Type, Idempotency-Key, X-Live-Code, Last-Event-ID`.
- **Ids:** hunts and calls are ULIDs; `share_id` is 12 URL-safe characters; `view_token` is 43 URL-safe characters.
- **Languages:** BCP-47 with region, `hi-IN`, `te-IN`, `en-IN` in v1.

## 2. Shared objects

### Request (playbook `medicine_hunt`)

```json
{
  "medicine": {
    "query": "cisplatin 50 mg injection",
    "medicine_id": "cisplatin",
    "display": "Cisplatin",
    "strength": "50 mg",
    "form": "injection"
  },
  "quantity": 2,
  "unit": "vial",
  "area": "Ameerpet, Hyderabad",
  "needed_by": { "text": "kal subah 9 baje tak", "at": "2026-11-27T09:00:00+05:30" },
  "requester_first_name": "Ravi",
  "language": "hi-IN"
}
```

`medicine_id`, `strength`, `form`, `needed_by.at` may be `null`. `quantity` >= 1 (default 1). `requester_first_name` is 1 to 30 letters, first name only.

### CallResult

See `ARCHITECTURE.md` section 6. Fields: `in_stock`, `quantity_available`, `unit`, `price_inr`, `price_basis` (`per_unit` or `total`), `mrp_inr`, `hold_agreed`, `hold_quantity`, `hold_until_text`, `hold_until`, `readback_confirmed`, `alternative_shop`, `substitute_offered`, `restock_eta_text`, `notes`, `language`.

### Verification

For a reported in-stock answer, both `result.binding` and `verification.binding` carry `checks` (Medicine, Strength, Quantity, Price, Hold) and plain-language `reasons`. Each check is `matched`, `different` or `not said`. These fields are optional for older recordings. Medicine, strength and price basis conflicts downgrade stock to `needs_check`. A smaller quantity stays partial. A missing price basis clears the label. A shop promise anywhere in the call or an affirmed reservation in the read-back supports an existing hold claim. Otherwise stock may remain `confirmed` with null hold agreement, no hold time and no held units. Read `hold_agreed` before displaying a reservation. Hosted evidence uses the English transcript.

```json
{
  "decision": "confirmed",
  "reasons": [],
  "deterministic": { "readback_affirmed": true, "numbers_match": true, "evidence_found": true },
  "verifier": { "provider": "sarvam", "agrees": true, "latency_ms": 1840 },
  "evidence": [
    { "field": "price_inr", "quote": "चार सौ बीस का एक।", "speaker": "shop" },
    { "field": "hold_agreed", "quote": "हाँ, रख देंगे।", "speaker": "shop" }
  ]
}
```

`decision` is one of `confirmed`, `available`, `no_stock`, `needs_check`. `verifier.provider` is `sarvam`, `gemini` or `none`; `agrees` is `null` when unavailable.

### Shop (public view; never includes a phone number, except `contact_phone` in nearby-live)

```json
{ "id": "demo-sai-medicals", "name": "Sai Medicals", "area": "Ameerpet", "address": "Shop 4, near Ameerpet bus stop", "languages": ["hi-IN", "te-IN"], "is_demo": true, "lat": 17.4374, "lng": 78.4482 }
```

nearby-live (ADR-020) adds `distance_m` (metres from the user) and `contact_phone` (the shop's own public number, E.164 `+91...`, so the family can call to reserve). `contact_phone` is never sent in `GET /api/share/{share_id}` and never logged.

### Statuses

- Hunt: `dialing`, `found`, `exhausted`, `cancelled`, `failed`.
- Call: `queued`, `ringing`, `talking`, `confirmed`, `available`, `no_stock`, `no_answer`, `no_result`, `needs_check`, `stopped`, `failed`.
- `end_reason`: `completed`, `no_answer`, `busy`, `rejected`, `voicemail`, `silent`, `early_stop`, `cancelled`, `timeout`, `hung_up`, `wrong_number`, `error`.

Hosted calls whose notes have not arrived `CALL_RESULT_TIMEOUT_S` seconds after placement (default 150) emit terminal `call.updated` with `status=no_result`, `end_reason=timeout` and no stock decision. Count them with unanswered calls. A signed late result can replace only this outcome while the hunt is still dialing. It follows the normal consent and verification path. After the hunt ends it stays in the private, in-memory late evidence log, outside the event stream, snapshots and replays. Opt-outs still apply.

Timing out does not hang up a hosted call. If the notes deadline is shorter than the ring and conversation budgets combined, the dial slot stays reserved until those budgets expire or the callback arrives.

If every real placement fails before provider acceptance, the hunt ends `failed` with a localized `summary.spoken`. Each failed call still has `status=failed` and `end_reason=error`. A guard refusal or a failure after placement is not a provider outage. A hunt with only busy or unanswered lines ends `exhausted` and suggests trying again in 30 minutes. Both screens offer manual calls only for real shops with a public `contact_phone`.

## 3. REST endpoints

### `GET /healthz`

`200 {"status": "ok"}`. Process is up. No dependencies checked.

### `GET /readyz`

`200` when the DB answers and playbooks loaded; `503` otherwise.

```json
{ "status": "ready", "checks": { "db": "ok", "playbooks": "ok", "allowlist": "3 loaded", "sarvam_key": "present", "vobiz_keys": "present" } }
```

### `GET /api/config`

```json
{
  "mode": "demo",
  "live_available": false,
  "live_reasons": ["APP_MODE is demo"],
  "limits": { "max_parallel_calls": 8, "call_max_duration_s": 90, "ring_timeout_s": 20, "line_wait_max_s": 60 },
  "call_window": { "start": "09:00", "end": "21:30", "tz": "Asia/Kolkata", "open_now": true },
  "languages": ["hi-IN", "te-IN", "en-IN"],
  "playbooks": [{ "id": "medicine_hunt", "title": "Find a medicine nearby" }],
  "demo_scenarios": [
    {
      "id": "found", "playbook": "medicine_hunt", "title": "Cisplatin 50 mg, found at Sai Medicals",
      "sample_utterance": "Papa ke liye Cisplatin 50 mg injection chahiye, do vial, Ameerpet ke paas, kal subah tak. Naam Ravi.",
      "medicine_id": "cisplatin",
      "request": { "...": "the Request the recording was made for" }
    },
    { "id": "not_found", "playbook": "medicine_hunt", "title": "Rabies immunoglobulin, not found", "sample_utterance": "...", "medicine_id": "rabies_immunoglobulin", "request": { "...": "Request" } }
  ],
  "capabilities": { "server_stt": false, "server_tts": false, "parser": "rules" }
}
```

Added for the finale (ADR-020): `live_mode` (`"demo"`, `"hybrid"` or `"nearby"`; nearby wins over hybrid), `nearby_live` (bool) and `allow_holds` (bool).

Extensions added with the keyless web page (28 Nov 2026): `sample_utterance` is a sentence to say or type, `medicine_id` and `request` say what the recording is about (the page compares them with what the person asked for and tells them how the replay differs), and `capabilities` says what the server can do without the browser's help.

### `POST /api/intake/transcribe`

`multipart/form-data`: `audio` (WAV, 16 kHz mono PCM, max 30 s, max 1 MB), optional `language_hint`.

```json
{ "text": "पापा के लिए Cisplatin 50 mg इंजेक्शन चाहिए, दो वायल, Ameerpet के पास, कल सुबह तक। नाम रवि।", "language": "hi-IN", "confidence": 0.91, "duration_s": 6.4 }
```

Empty speech returns `200` with `"text": ""` and `"confidence": 0`; the client shows the unclear-audio message (FR-IN-6). Rate limit: 60 per hour per IP.

Without a Sarvam key (or until the server-side path is wired) this endpoint answers `503 stt_unavailable`, and the web page uses the browser's own speech recognition (Chrome and Edge) or typing instead.

### `POST /api/intake/parse`

```json
{ "text": "Papa ke liye Cisplatin 50 mg injection chahiye, do vial, Ameerpet ke paas, kal subah tak. Naam Ravi.", "language": "hi-IN", "playbook": "medicine_hunt", "previous": null }
```

`previous` carries the current request when the user edits by voice ("nahi, 25 mg"); only changed fields are replaced.

Response:

```json
{
  "request": { "...": "Request object" },
  "confidence": { "medicine": 0.95, "strength": 0.97, "quantity": 0.99, "area": 0.9, "requester_first_name": 0.98 },
  "missing": [],
  "clarify": null,
  "readback": {
    "text": "Cisplatin 50 mg इंजेक्शन, दो वायल, Ameerpet के पास, कल सुबह 9 बजे तक, Ravi के नाम पे। सही है?",
    "language": "hi-IN",
    "display": "Cisplatin 50 mg injection, do vial, Ameerpet ke paas, kal subah 9 baje tak, Ravi ke naam pe. Sahi hai?"
  },
  "parser": "rules",
  "medicine_source": "catalog"
}
```

`parser` is `"rules"` for the built-in keyless parser (`app/core/intake_rules.py`, driven by `playbooks/medicine_hunt/intake_lexicon.yaml`) or `"rules+llm"` when the Sarvam LLM assist filled the medicine.

`medicine_source` says where the medicine came from: `"catalog"` (an entry in `data/medicines.seed.json`), `"as_said"` (not in the catalogue: the user's own words, unit `strip` unless said), `"llm"` (the assist picked it out of a loose sentence) or `null` (no medicine yet: the clarify question asks which). For `as_said` and `llm` the page shows "Name as you said it, please check spelling" and keeps Call disabled until the user confirms the spelling. Greetings and "I need" words (`filler_words` in the lexicon: "hello", "namaste", "నాకు", "mujhe", "please") are never a medicine, a name or a place. Restricted names, and near spellings of them, answer `422 restricted_medicine` as for catalogue entries.

**LLM assist.** Only when the rules found no medicine, and only with `SARVAM_API_KEY` set and `INTAKE_LLM_ENABLED=true`, the service sends the text to the Sarvam chat API with `playbooks/medicine_hunt/intake_assist_prompt.md` and asks for `{medicine, strength, quantity, unit, name, area}` as JSON (`app/core/intake_llm.py`). Every returned value is checked in code against the user's words: a medicine, name or area must be a run of at most 4 words the user said, a strength or quantity must use a number the user said, a unit must be a known unit. Anything else is dropped, so the model can never invent or substitute a medicine. Any failure (timeout, error, bad JSON) means the rules' answer is returned unchanged. `readback` is `null` while anything is missing or a `clarify` question is open. `quantity` is `null` when the person did not say it (the hunt then searches for 1). Bare answers to a clarify question ("50 mg", "Ravi") are sent with `previous` set to the current request.

Spoken text objects (`readback`, `clarify.question`, `summary.spoken`, `notify.updated.message`) all have the same shape: `text` is what TTS speaks (Devanagari for Hindi, Telugu script for Telugu), `display` is what the English UI shows (Hinglish in Latin script for Hindi) or `null` to show `text`. The web sends `text` (never `display`) to `/api/tts`.

With a clarify question:

```json
{
  "clarify": {
    "field": "medicine",
    "question": { "text": "Cisplatin या Carboplatin?", "language": "hi-IN", "display": "Cisplatin ya Carboplatin?" },
    "options": [ { "label": "Cisplatin", "value": "cisplatin" }, { "label": "Carboplatin", "value": "carboplatin" } ]
  }
}
```

Restricted medicine: `422 restricted_medicine` (`application/problem+json`) with two extra members: `medicine_id` and `spoken` (a spoken text object in the person's language: the medicine cannot be searched, ask the hospital pharmacy).

### `POST /api/tts`

```json
{ "text": "Mil gaya. Sai Medicals, bus stop ke paas...", "language": "hi-IN", "purpose": "result" }
```

Returns `audio/wav` (24 kHz for the browser). Max 500 characters. Header `X-Cache: hit` or `miss`.

Without a Sarvam key (or until the server-side path is wired) this endpoint answers `503 tts_unavailable`, and the web page reads the result aloud with the browser's speech synthesis. When the browser has no voice for the language (Telugu is often missing), it reads the roman-script `display` text with an Indian English voice.

### `POST /api/hunts`

Headers: `Idempotency-Key` (recommended, any 8 to 64 chars), `X-Live-Code` (live only).

```json
{
  "playbook": "medicine_hunt",
  "mode": "demo",
  "scenario": "found",
  "request": { "...": "Request object" },
  "include_simulated": false,
  "callback_phone": null,
  "speed": 1
}
```

- `scenario` is required for `demo` unless `request.medicine.medicine_id` matches a recorded scenario, which then selects it. Ignored for `live`. A demo hunt always replays the scenario's own request, not the one sent.
- `speed` (demo only, 0.25 to 8, default `DEMO_SPEED`) plays the recording faster; `event.at` timestamps advance at the same rate, so clients can read them as scenario time.
- `include_simulated` (P1) makes a hybrid live hunt.
- `callback_phone` (P1, live only) must be allowlisted.

`201`:

```json
{ "hunt_id": "01JDR8Y6Q4T9V2M7K3N5P8W1ZC", "view_token": "x6L...43chars", "share_id": "Qm3vT8pX2aLs", "status": "dialing", "stream_url": "/api/hunts/01JDR8Y6Q4T9V2M7K3N5P8W1ZC/events?token=x6L..." }
```

Errors: `400`, `403 live_code_invalid`, `409 idempotency_conflict` (same key, different body), `422 restricted_medicine`, `423 outside_call_window`, `429`, `503 live_unavailable`. Repeating the same key with the same body returns the original `201` body.

Live hunts (hybrid and nearby) never take a field from a demo scenario. `request` is resolved once at creation (`app/services/live_request.py`): with a `medicine_id`, the display, form, default unit and a single listed strength come from the catalogue, and a strength or form the catalogue does not list is refused; without one, the name is kept as said and the unit defaults to `strip`. A restricted medicine is refused by id or by name (`422 restricted_medicine`). A missing request, medicine, first name or language, an unknown unit, a quantity outside 1 to 50, or (hybrid) a missing area gives `400 invalid_request` with a `detail` naming what to fix, before anything is dialled. A missing quantity is 1.

nearby-live (`live_mode: "nearby"`): send `"mode": "live"`, the `X-Live-Code` header (required) and `"nearby_plan_id"` from `POST /api/nearby/locate`, sent only when the user pressed "Call these N shops". Nothing is dialled without it. The plan fixes the place and the shops; each shop is re-checked before its call, so a number called since the list was shown is skipped. `location`, `scenario` and `include_simulated` are ignored. Extra errors: `409 confirmation_required` (no `nearby_plan_id`), `409 confirmation_expired` (unknown, used or older than 15 minutes: look up again), `404 no_shops_nearby` (every shop on the list was called since it was confirmed), `429 rate_limited` (`NEARBY_MAX_HUNTS_PER_DAY`).

### `POST /api/nearby/locate`

nearby-live only (otherwise `404`). Header `X-Live-Code` (required, `403 live_code_invalid`). Body: `location` (browser coordinates, after "Use my location"), `area` (what the user typed or said) or both, and optionally `prefer` (`"gps"` or `"area"`). Places no call. The user's location wins over a named area. If both are given and are more than max(5 km, 2 x `NEARBY_RADIUS_M`) apart, nothing is searched and the reply asks the page to let the user choose; send the choice back as `prefer`:

```json
{ "status": "choose_location", "gps": { "label": "Near Tirupati", "city": "Tirupati", "state": "Andhra Pradesh" }, "named": { "label": "Ameerpet, Hyderabad", "city": "Hyderabad", "state": "Telangana", "text": "Ameerpet" }, "distance_km": 491.2 }
```

Otherwise `200` with the list the user confirms:

```json
{ "status": "ready", "plan_id": "k3...", "unavailable": null, "basis": "gps", "label": "Near Tirupati", "name": "Tirupati", "city": "Tirupati", "state": "Andhra Pradesh", "language": "te-IN", "source": "google", "found": 5, "callable": 4, "shops": [ { "name": "Lakshmi Medicals", "area": "Gandhi Road", "distance_m": 110, "open_now": true, "phone_last4": "1111" } ] }
```

`callable` counts shops that pass the dial guard today (not on the do-not-call list, not called yet today), so a second lookup after a hunt offers only shops not called today ("Call more shops nearby?"); with none, `plan_id` is `null` and `unavailable` says why, as `{code, message}` with its own message per state: `daily_hunt_cap_reached` (`NEARBY_MAX_HUNTS_PER_DAY` confirmed hunts used), `daily_call_cap_reached` (`MAX_LIVE_CALLS_PER_DAY` dials used), `all_called_today` (every shop found was dialled today or is on the do-not-call list), `no_phone_numbers`, `no_callable_numbers`, `kill_switch_active`, `live_dial_disabled`. A lookup never counts against any daily cap: only a dial counts against a number's limit (`record_call`, just before the phone rings) and only a confirmed hunt counts against `NEARBY_MAX_HUNTS_PER_DAY`. `label` may already start with "Near" ("Near Tirupati"); `name` is the place alone ("Tirupati") for sentences that add their own "near", and a GPS hunt stores `name` as `request.area`. Outside calling hours the reply is `423 outside_call_window` with the detail "Calls are allowed 09:00 to 21:30 IST." (from `CALL_WINDOW_START`/`CALL_WINDOW_END`). Shops carry the last 4 digits of the number only. A plan is used once and expires after 15 minutes. Errors: `400 location_missing`, `404 location_not_found`, `423 outside_call_window`, `502 map_unavailable`.

Call `end_reason` values added for nearby-live consent (ADR-020), each with call status `no_answer`: `declined` (the shop said no; the number goes on the do-not-call list), `no_consent` (silence or an unclear reply twice), `automated_line` (an IVR or no human speech).

### `GET /api/hunts/{hunt_id}?token=...`

Returns the snapshot (also the `data` of `hunt.snapshot`):

```json
{
  "hunt": {
    "id": "01JDR8...", "playbook": "medicine_hunt", "mode": "demo", "scenario": "found",
    "status": "dialing", "request": { "...": "Request" },
    "requested_quantity": 2, "held_quantity": 0, "winner_call_id": null,
    "created_at": "2026-11-26T09:00:00Z", "started_at": "2026-11-26T09:00:00Z", "ended_at": null,
    "summary": null
  },
  "calls": [
    {
      "id": "01JDR8...", "seq": 1, "worker": "demo",
      "shop": { "...": "Shop" },
      "status": "ringing", "end_reason": null, "language": "hi-IN", "line_wait": false,
      "dialed_at": "2026-11-26T09:00:00Z", "answered_at": null, "ended_at": null,
      "captions": [], "result": null, "verification": null
    }
  ],
  "last_seq": 9
}
```

`captions` holds the last 20 captions per call. `summary` (terminal hunts):

```json
{
  "best_call_id": "01JDR8...",
  "holds": ["01JDR8..."],
  "available": [],
  "referrals": [ { "name": "Gandhi Medical Hall", "from_call_id": "01JDR8..." } ],
  "needs_check": [],
  "spoken": {
    "text": "मिल गया। Sai Medicals, बस स्टॉप के पास, दो वायल, 420 रुपये एक, कल सुबह 9 बजे तक आपके नाम पे।",
    "language": "hi-IN",
    "display": "Mil gaya. Sai Medicals, bus stop ke paas, do vial, 420 rupaye ek, kal subah 9 baje tak aapke naam pe."
  }
}
```

After an early stop, `hunt.updated` is sent at once with the terminal status and `summary: null`, then sent again with the same status and the filled `summary` when every call is terminal.

### `GET /api/hunts/{hunt_id}/events?token=...`

Server-Sent Events, see section 4. Optional `after=<seq>` when `Last-Event-ID` is not available.

### `POST /api/hunts/{hunt_id}/cancel?token=...`

`202 {"status": "cancelling"}`. All calls reach a terminal status within 5 s.

### `GET /api/share/{share_id}`

```json
{ "snapshot": { "...": "redacted HuntSnapshot at start" }, "events": [ { "...": "redacted envelopes in order" } ], "recorded_at": "2026-11-26T09:00:00Z" }
```

Approved summary fields only (`public_replay` in `app/services/hunts.py`): statuses, timings, numbers (quantity, price, hold quantity), the decision and its reasons, shop public views and referral shop names. Removed: every `call.caption` event (so `seq` can skip), caption lists, verification `evidence` quotes, free-text result fields (`hold_until_text`, `alternative_shop`, `substitute_offered`, `restock_eta_text`, `notes` become `null`), `needed_by.text`, the summary's `spoken` text and the notify `message`, `contact_phone`, `callback_phone` and tokens. `requester_first_name` becomes its initial ("R."). The page shows "Not shared in replays" where a quote would be. `404` if unknown.

### `GET /api/shops?scenario=found`

Demo shop list for the scenario (public view, no phones): `{ "scenario": "found", "shops": [ Shop ] }`.

### Stopping live runs

No admin kill endpoint is implemented in this build. To stop an active hunt, call `POST /api/hunts/{hunt_id}/cancel?token=...` (the UI button **Stop all calls** on Vobiz, or **Stop new calls** on Sarvam; Sarvam cannot end an already-connected call, so connected calls finish on their own), or stop the server with Ctrl+C and set `LIVE_DIAL_ENABLED=false`.

Live calls use deterministic checks on the transcript (read-back affirmation and number matching), with no LLM verifier.

### Vobiz (called by Vobiz only)

- `POST /vobiz/answer?call_id=...&sig=...` called when the shop answers. Verifies the Vobiz signature and `sig` (HMAC-SHA256 of `call_id` with `APP_SECRET`), then returns `application/xml` with a bidirectional `<Stream>` to `wss://<host>/vobiz/media?call_id=...&sig=...` (`ARCHITECTURE.md` section 11.2). Unknown or invalid: `403`.
- `POST /vobiz/ring?call_id=...` and `POST /vobiz/hangup?call_id=...` signed callbacks (`X-Vobiz-Signature` headers). Deduped on (`CallUUID`, `Event`); reply `200` quickly, because Vobiz retries non-200 responses up to 3 times.
- `WS /vobiz/media?call_id=...&sig=...` Vobiz audio stream (`start`, `media`, `stop` JSON events, μ-law 8 kHz). Invalid `sig` or unknown call: close with code 1008.

### Sarvam Voice Agents (called by Sarvam only, `CALL_BACKEND=sarvam`)

- `POST /sarvam/webhook` the result of one call: `attempt_id`, `status` (`connected`, `no_answer`, `busy`, `failed`), `final_agent_variables`, `interaction_transcript`, and our `webhook_config.metadata` (`hunt_id`, `call_id`, `sig` = hex HMAC-SHA256 of `hunt_id:call_id` with `APP_SECRET`). Replies: `403` bad signature, `400` body not a JSON object, else `200` with `{"status": "ok" | "duplicate" | "unknown_call" | "attempt_mismatch"}`. Contract and variables: `docs/SARVAM_AGENT.md`.
- `GET /api/config` carries `call_backend` (`"vobiz"` or `"sarvam"`) so the page can say the transcript arrives when each call ends.

## 4. Server-Sent Events

Framing:

```
id: 17
event: call.updated
data: {"v":1,"seq":17,"type":"call.updated","hunt_id":"01JDR8...","at":"2026-11-26T09:00:04.000Z","data":{"call_id":"01JDR8...","status":"talking","line_wait":false,"answered_at":"2026-11-26T09:00:04.000Z"}}

: ping
```

Rules:

1. On connect without `Last-Event-ID`, the first event is `hunt.snapshot` whose `seq` equals the current last seq.
2. With `Last-Event-ID: N`, the server replays every event with `seq > N`, then streams live.
   The page shows "Reconnecting..." during an interruption. A closed EventSource retries the same stream with `after=<last applied seq>` and a delay capped at 15 seconds. It never starts another hunt.
3. `seq` strictly increases per hunt. Clients ignore any event with `seq` <= the last applied.
4. A ping comment every 15 s. Clients treat 45 s of silence as a dropped connection.
5. When the hunt is terminal and all calls are terminal, the server sends the last events and closes the stream; the client does not reconnect after it has seen a terminal `hunt.updated` and every call terminal.

### Event types and `data`

| `type` | `data` |
|---|---|
| `hunt.snapshot` | HuntSnapshot (section 3) |
| `hunt.updated` | `{ "status", "held_quantity", "winner_call_id", "summary" }` (`summary` only when terminal) |
| `call.updated` | `{ "call_id", "status", "end_reason"?, "line_wait", "language"?, "dialed_at"?, "answered_at"?, "ended_at"? }` |
| `call.caption` | `{ "call_id", "caption_id", "speaker": "agent" or "shop", "text", "text_en"?, "language", "at" }` |
| `call.result` | `{ "call_id", "status", "result": CallResult, "verification": Verification }` |
| `notify.updated` | `{ "channel": "browser", "voice" or "sms", "status": "pending", "sent", "failed" or "skipped", "message"?: SpokenText }` |

`text_en` is filled when `ENABLE_CAPTION_TRANSLATION=true` (live) or provided by the demo scenario; otherwise `null`.

## 5. Contract tests

- `packages/contracts/fixtures/events.examples.json` holds one example envelope per type and status; `hunt.found.events.json` holds the full event log of the found demo scenario (seq 0 is the first-connect snapshot), for reducer tests and UI work without the voice service. Both apps validate them: Python with `jsonschema` against `events.schema.json` and against the pydantic models; TypeScript with the zod schemas. Both files were generated from the demo scenarios and validated against the schema on 26 Nov 2026; regenerate them when the schema or scenarios change.
- The voice service validates every emitted event against the schema in tests (`tests/contract/test_emitted_events.py` runs both demo scenarios end to end).
- Renaming a field or status means: schema, this doc, pydantic models, zod schemas, fixtures, UI copy, all in one change.
