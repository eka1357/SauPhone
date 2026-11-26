# SPIKE_NOTES.md

Ground truth from real experiments. When this file and an agent's memory of an API disagree, this file wins. Fill it during M1 and after every live test (`docs/TESTING.md` section 11). Mask phone numbers.

---

## 1. Versions in use

| Package | Version | Date checked |
|---|---|---|
| pipecat-ai | | |
| sarvamai | | |
| pipecat-vobiz | | |
| fastapi | | |
| next | | |

## 2. Pipecat APIs we actually use (copy working snippets)

- Transport and serializer for Vobiz audio (`pipecat_vobiz` imports, `parse_vobiz_start`, params):
- Reading `call_id` and `sig` from the media WebSocket query string:
- `SarvamRealtimeSTTService` settings and live update call:
- `SarvamLLMService` with `reasoning_effort="none"` and tools (how tools are declared and handlers registered):
- `SarvamTTSService` at 8 kHz and voice persona:
- Speaking a fixed line (`TTSSpeakFrame` or pre-rendered audio) and adding it to context:
- Ending the pipeline gracefully so Vobiz hangs up (`auto_hang_up`):
- Vobiz hang-up endpoint (exact path) and callback signature check (which header, what is signed):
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
