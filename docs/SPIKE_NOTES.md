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
  - `from pipecat.services.sarvam.stt import SarvamRealtimeSTTService`
  - `SarvamRealtimeSTTService(api_key=..., endpointing="vad", sample_rate=8000, keyterms=[...], settings=SarvamRealtimeSTTService.Settings(model="saaras:v4", language=Language.HI_IN, mode="transcribe", stream_type="fast", silence_duration_ms=500))`
  - `stream_type` and `silence_duration_ms` belong inside `Settings`; `endpointing`, `sample_rate`, and `keyterms` are constructor kwargs. No Pipecat VAD analyzer anywhere (fought Sarvam server VAD).
- `SarvamLLMService` with `reasoning_effort="none"` and tools (how tools are declared and handlers registered):
  - `from pipecat.services.sarvam.llm import SarvamLLMService`
  - `from pipecat.adapters.llm.schemas.function_schema import FunctionSchema`
  - `from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema`
  - `SarvamLLMService(api_key=..., settings=SarvamLLMService.Settings(model="sarvam-105b", reasoning_effort="none", system_instruction=<rendered call_prompt.md>, max_tokens=150))`
  - Declare tools via `ToolsSchema(standard_tools=[FunctionSchema(name=..., description=..., properties=..., required=...)])` passed to `LLMContext(messages=[], tools=tools_schema)`.
  - Register handlers with `llm.register_function(name, handler, cancel_on_interruption=False)`; reply via `await params.result_callback({...})`. For `end_call`, pass `properties=FunctionCallResultProperties(run_llm=False)` so no follow-up LLM turn runs before goodbye.
- `SarvamTTSService` at 8 kHz and voice persona:
  - `from pipecat.services.sarvam.tts import SarvamTTSService`
  - `SarvamTTSService(api_key=..., sample_rate=8000, settings=SarvamTTSService.Settings(model="bulbul:v4-flash", voice=<voice_id>, language=Language.HI_IN, pace=1.0, min_buffer_size=30, enable_preprocessing=True))`
  - `model="bulbul:v4-flash"` must be explicit (Pipecat defaults to `bulbul:v3`). Constructor `sample_rate=8000` controls TTS output rate. Voice ids must be v4-flash persona ids (`name_language_style`).
- Speaking a fixed line (`TTSSpeakFrame` or pre-rendered audio) and adding it to context:
  - `frame = TTSSpeakFrame(text=greeting_text); frame.interruptible = False` (`interruptible` has `init=False`; `append_to_context` defaults to `True`).
  - `LLMContextAggregatorPair(context, user_params=LLMUserAggregatorParams(user_turn_strategies=UserTurnStrategies(start=[ExternalUserTurnStartStrategy()], stop=[ExternalUserTurnStopStrategy(timeout=0.2, wait_for_transcript=True)]), user_mute_strategies=[MuteUntilFirstBotCompleteUserMuteStrategy()], user_idle_timeout=8.0, user_turn_stop_timeout=3.0))` keeps the user muted until the fixed disclosure greeting finishes playing, so an opening "hello" cannot trigger the LLM ahead of the greeting.
- Ending the pipeline gracefully so Vobiz hangs up (`auto_hang_up`):
  - Queue uninterruptible goodbye `TTSSpeakFrame`, then push `EndWorkerFrame(reason=...)` downstream (`await worker.queue_frame(EndWorkerFrame(reason=...))`) so queued goodbye audio flushes before pipeline shutdown. Keep `VobizFrameSerializer.InputParams(auto_hang_up=False)` and call `VobizProvider.hangup_call(vobiz_call_id)` in a `finally` block (HTTP `404` is treated as already ended).
- Vobiz hang-up endpoint (exact path) and callback signature check (which header, what is signed):
  - Make Call (`vobiz.ai/docs/call/make-call`): `POST https://api.vobiz.ai/api/v1/Account/{VOBIZ_AUTH_ID}/Call/` with `X-Auth-ID` and `X-Auth-Token`. Docs example shows `from` without leading `+` (e.g. `918064264631`) and `to` with `+91`; confirmed working in M1.1 echo test. Response returns `request_uuid`.
  - Hang up / cancel call (`vobiz.ai/docs/call/...` and verified in `pipecat_vobiz.serializer._hang_up_call`): `DELETE https://api.vobiz.ai/api/v1/Account/{VOBIZ_AUTH_ID}/Call/{call_uuid}/` with `X-Auth-ID` and `X-Auth-Token`; returns `204 No Content` (or `404` if already ended).
  - Callback signature check (`vobiz.ai/docs/concepts/callbacks`): base URL = `PUBLIC_BASE_URL` (trailing slash stripped) + request path (no query string). Verify `X-Vobiz-Signature-V3` + `X-Vobiz-Signature-V3-Nonce` as `base64(HMAC-SHA256(VOBIZ_AUTH_TOKEN, f"{base_url}.{nonce}"))`, falling back to `X-Vobiz-Signature-V2` + `X-Vobiz-Signature-V2-Nonce` as `base64(HMAC-SHA256(VOBIZ_AUTH_TOKEN, f"{base_url}{nonce}"))` when V3 headers are absent. Fail closed with `403`. Query string is not covered by V2/V3, so `/vobiz/answer` and `WS /vobiz/media` also verify `sig = HMAC-SHA256(APP_SECRET, call_id)`.
- Idle handling (`user_idle_timeout` handler) and how line wait pauses it:
  - `@user_aggregator.event_handler("on_user_turn_idle")` fires once per bot turn and does not re-prompt the LLM. First idle speaks `agent.line_wait_check`; second idle sets `end_reason="unclear"`, speaks `agent.goodbye` (uninterruptible), and queues `EndWorkerFrame`. When `state.line_wait` is `True`, idle events are ignored; any shop speech frame clears `state.line_wait` and resets the idle counter.
- Metrics observer output format:
  - `PipelineWorker(..., params=PipelineParams(audio_in_sample_rate=8000, audio_out_sample_rate=8000, enable_metrics=True, enable_usage_metrics=True), observers=[MetricsLogObserver(), metrics_observer], processor_unusable_policy=ProcessorUnusablePolicy.END)` with `runner = WorkerRunner(handle_sigint=False, handle_sigterm=False); await runner.add_workers(worker); await runner.run()` (`runner.run(worker)` is deprecated in Pipecat 1.17.0).
  - `MetricsLogObserver` logs numeric TTFB/processing/usage metrics at `DEBUG`; `_CallMetricsObserver` collects `TTFBMetricsData` (STT/LLM/TTS), `LLMUsageMetricsData.value.reasoning_tokens` (logged once at `INFO`, expected `0`), and `first_audio_after_hello_ms` without ever logging text.

## 3. Voices chosen

| Language | Persona id | Why (heard on a real phone) | Reviewer |
|---|---|---|---|
| hi-IN | aparna_hi_customer (alternatives: ritu_hi_customer, shubh_hi_customer) | Configured for M1.2 live test; pending ear review | pending |
| te-IN | kavitha_te_conversation (alternative: pooja_te_conversation) | Configured for M1.4 Telugu test; pending ear review | pending |
| en-IN | simran_en_customer (alternative: neha_en_customer) | Configured for M1.4 English test; pending ear review | pending |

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

- M1.1 echo test confirmed: Vobiz dialed the allowlisted phone from the +91 number and echoed bidirectional 8 kHz mu-law audio cleanly.
- `pipecat-ai 1.17.0` type annotation on `SarvamLLMService.Settings.reasoning_effort` lists `Literal["low", "medium", "high"] | None | NotGiven`, even though `_build_chat_completion_params` forwards any non-None string (`"none"`) straight to Sarvam's API; cast `"none"` for mypy and verify `reasoning_tokens == 0` in usage metrics.
- `TTSSpeakFrame.interruptible` has `init=False`, so it must be set after construction (`frame = TTSSpeakFrame(text=...); frame.interruptible = False`).
- `MuteUntilFirstBotCompleteUserMuteStrategy` is required on `LLMUserAggregatorParams` so a shop's opening "hello" cannot trigger an LLM response ahead of the fixed AI disclosure greeting (INV-2).
- `end_call` passes `FunctionCallResultProperties(run_llm=False)` so Pipecat does not run an extra LLM completion before the fixed goodbye line and `EndWorkerFrame`.
- `pipecat.services.sarvam.stt` logs transcripts at `DEBUG` (`Transcription: [...]`); `app/services/logging.py` filters out `pipecat.*` below `INFO` (except `MetricsLogObserver`) to enforce INV-5 even if `LOG_LEVEL=DEBUG` is set.
