# SPIKE_NOTES.md

Ground truth from real experiments. When this file and an agent's memory of an API disagree, this file wins. Fill it during M1 and after every live test (`docs/TESTING.md` section 11). Mask phone numbers.

---

## 1. Versions in use

| Package | Version | Date checked |
|---|---|---|
| pipecat-ai | 1.17.0 | 2026-11-26 |
| sarvamai | 0.1.28 | 2026-11-26 |
| pipecat-vobiz | 0.1.1 | 2026-11-26 |
| fastapi | 0.165.0 | 2026-11-26 |
| next | | |

## 2. Pipecat APIs we actually use (copy working snippets)

- Transport and serializer for Vobiz audio (`pipecat_vobiz` imports, `parse_vobiz_start`, params):
  - `from pipecat_vobiz import VobizFrameSerializer, parse_vobiz_start`
  - `from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams, FastAPIWebsocketTransport`
  - `start = await parse_vobiz_start(websocket)` returns `{"stream_id", "call_id", "encoding", "sample_rate"}`.
  - `VobizFrameSerializer(stream_id=..., call_id=..., auth_id=..., auth_token=..., params=VobizFrameSerializer.InputParams(encoding=start["encoding"], vobiz_sample_rate=start["sample_rate"], auto_hang_up=True))` (verified in `pipecat_vobiz.serializer` source: `auto_hang_up=True` calls `DELETE https://api.vobiz.ai/api/v1/Account/{auth_id}/Call/{call_id}/` on `EndFrame`/`CancelFrame`).
  - `FastAPIWebsocketTransport(websocket=websocket, params=FastAPIWebsocketParams(audio_in_enabled=True, audio_out_enabled=True, add_wav_header=False, serializer=serializer))`.
  - Note for echo testing: `VobizFrameSerializer.deserialize` yields `InputAudioRawFrame`, while `BaseOutputTransport` only plays `OutputAudioRawFrame`, so the temporary M1.1 echo pipeline converts `InputAudioRawFrame` to `OutputAudioRawFrame`.
- Reading `call_id` and `sig` from the media WebSocket query string:
  - FastAPI `@router.websocket("/media")` query parameters `call_id: str = Query(default="")`, `sig: str = Query(default="")`. Verify `hmac.compare_digest(HMAC-SHA256(APP_SECRET, call_id).hexdigest(), sig)` before reading stream frames; accept then `await websocket.close(code=1008)` on failure.
- `SarvamRealtimeSTTService` settings and live update call:
- `SarvamLLMService` with `reasoning_effort="none"` and tools (how tools are declared and handlers registered):
- `SarvamTTSService` at 8 kHz and voice persona:
- Speaking a fixed line (`TTSSpeakFrame` or pre-rendered audio) and adding it to context:
- Ending the pipeline gracefully so Vobiz hangs up (`auto_hang_up`):
- Vobiz hang-up endpoint (exact path) and callback signature check (which header, what is signed):
  - Make Call (`vobiz.ai/docs/call/make-call`): `POST https://api.vobiz.ai/api/v1/Account/{VOBIZ_AUTH_ID}/Call/` with `X-Auth-ID` and `X-Auth-Token`. Docs example shows `from` without leading `+` (e.g. `918064264631`) and `to` with `+91`; verify on first live call and record if `+` is needed on `from`. Response returns `request_uuid`.
  - Hang up / cancel call (`vobiz.ai/docs/call/...` and verified in `pipecat_vobiz.serializer._hang_up_call`): `DELETE https://api.vobiz.ai/api/v1/Account/{VOBIZ_AUTH_ID}/Call/{call_uuid}/` with `X-Auth-ID` and `X-Auth-Token`; returns `204 No Content` (or `404` if already ended).
  - Callback signature check (`vobiz.ai/docs/concepts/callbacks`): base URL = `PUBLIC_BASE_URL` (trailing slash stripped) + request path (no query string). Verify `X-Vobiz-Signature-V3` + `X-Vobiz-Signature-V3-Nonce` as `base64(HMAC-SHA256(VOBIZ_AUTH_TOKEN, f"{base_url}.{nonce}"))`, falling back to `X-Vobiz-Signature-V2` + `X-Vobiz-Signature-V2-Nonce` as `base64(HMAC-SHA256(VOBIZ_AUTH_TOKEN, f"{base_url}{nonce}"))` when V3 headers are absent. Fail closed with `403`. Query string is not covered by V2/V3, so `/vobiz/answer` and `WS /vobiz/media` also verify `sig = HMAC-SHA256(APP_SECRET, call_id)`.
- Idle handling (`user_idle_timeout` handler) and how line wait pauses it:
- Metrics observer output format:

## 3. Voices chosen

| Language | Persona id | Why (heard on a real phone) | Reviewer |
|---|---|---|---|
| hi-IN | | | |
| te-IN | | | |
| en-IN | | | |

## 4. Latency measurements

| Date | Call | Language | First audio after hello (ms) | Reply p50 (ms) | Reply p95 (ms) | Notes |
|---|---|---|---|---|---|---|
| | | | | | | |

## 5. STT accuracy spot checks

| Utterance said | Transcript | Correct numbers? | Notes |
|---|---|---|---|
| चार सौ बीस का एक | | | |
| ढाई सौ | | | |
| हाँ जी, बिल्कुल सही | | | |

## 6. Live test log

| Date | Test id | People (masked) | Result | Issues and fixes |
|---|---|---|---|---|
| | | | | |

## 7. Native-speaker reviews

| Date | Reviewer | Language | Files reviewed | Changes |
|---|---|---|---|---|
| | | | | |

## 8. Decisions and surprises

-
