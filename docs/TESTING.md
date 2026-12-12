# TESTING.md

Testing standards for Sau Phone. A task is not done until its tests exist and pass (`AGENTS.md` section 8). Tests must never place real calls or use real phone numbers.

---

## 1. Strategy

| Layer | What | Tools | Runs |
|---|---|---|---|
| Unit (Python) | `app/core/*` pure logic: states, dial guard, numbers, verify rules, planner, readback, redaction | pytest | every commit |
| Unit (web) | reducer, status map, formatters, components | vitest, React Testing Library | every commit |
| Contract | events and fixtures valid against `events.schema.json` on both sides | jsonschema, pydantic, zod | every commit |
| Integration (Python) | orchestrator with demo scenarios, SSE resume, webhooks with signed requests, limits, per-hunt cancellation, fake telephony provider, Sarvam mocked with respx | pytest-asyncio, httpx AsyncClient | every commit |
| Golden (offline) | `number` and `affirmation` cases | pytest | every commit |
| Golden (online) | `shop_reply` and `intake` cases against Sarvam (and Gemini when configured) | `pytest -m golden` | before milestones, on prompt changes |
| Simulator | 12 chemist personas against the real prompt and tools, text only | `pnpm simulate` | on prompt, line or tool changes; before milestones |
| E2E | demo flows, resume, reduced motion, keyboard path, mic with fake audio, axe | Playwright, @axe-core/playwright | every PR touching web or contract |
| Performance | landing and app budgets | Lighthouse CI | M6 and M7 |
| Manual live | real calls to consenting volunteers | scripts in section 11 | M1, M3, M7, M8 |

Coverage targets: `app/core` 90% lines and every branch of `dial_guard` and `verify_rules`; voice service overall 75%; web `lib/` 85%. Coverage is a floor, not the goal: every invariant has a named test (`ARCHITECTURE.md` section 7.3).

## 2. Commands

```bash
pnpm check                          # ruff, mypy, pytest (unit, contract, integration, offline golden), eslint, tsc, vitest
pnpm e2e                            # Playwright against pnpm dev (demo mode), with axe
pnpm simulate                       # all personas; pnpm simulate -- --persona P07 for one; -- --llm for LLM-played personas
uv run --project apps/voice pytest -m golden     # online golden cases (needs SARVAM_API_KEY)
uv run --project apps/voice pytest -k dial_guard # one area
```

## 3. Python unit tests (must exist)

- `test_states.py`: every legal transition; every illegal one raises; terminal states are final.
- `test_dial_guard.py`: table test over mode, flags, kill flag, allowlist, consent, `do_not_call`, number format, window edges (08:59, 09:00, 21:30, 21:31 IST), daily and per-shop caps, concurrency. Each refusal reason asserted.
- `test_no_unguarded_dial.py`: scans `apps/voice/app` for the Vobiz Make Call path (`/Call/`) and asserts the only hit is in `telephony/vobiz_provider.py`.
- `test_numbers.py`: all `number` golden cases plus property checks (render then parse round-trips 1 to 999 for hi and en).
- `test_verify_rules.py`: all `affirmation` cases; decision table rows from `ARCHITECTURE.md` section 8, including verifier unavailable.
- `test_readback.py`: templates render for each language with no leftover `{placeholder}`.
- `test_log_redaction.py`: numbers masked, tokens dropped, captions never logged.
- `test_playbook_loader.py`: valid playbook loads; missing line, bad tool schema or unknown placeholder fails startup.
- `test_needed_by.py`: "kal subah 9 baje tak" gives tomorrow 09:00 IST; "aaj raat tak" gives today 21:00; none gives today 21:00.

## 4. Integration tests (must exist)

- `test_demo_found.py` and `test_demo_not_found.py`: run each scenario at `DEMO_SPEED=20` through the real orchestrator; assert every call's `expected_status` and the scenario `expected` block (winner, held quantity, stopped calls, referrals, spoken result); validate every emitted event against the schema; `seq` strictly increasing.
- `test_early_stop.py`: two fake live workers confirm 50 ms apart; exactly one `found` transition; the other active call ends `stopped` within 5 s (simulated clock).
- `test_sse_resume.py`: connect, read 5 events, disconnect, reconnect with `Last-Event-ID`, receive the rest with no gaps or duplicates.
- `test_backpressure.py`: a slow subscriber is disconnected, not allowed to block the orchestrator.
- `test_vobiz_callbacks.py`: valid `X-Vobiz-Signature` accepted; invalid rejected with 403; a retried callback (same `CallUUID` and `Event`) ignored; hangup causes mapped to call statuses; answer XML has `bidirectional="true"`, `audioTrack="inbound"` and 8 kHz.
- `test_media_ws_auth.py`: wrong `sig` closes with 1008.
- `test_limits.py`: `MAX_PARALLEL_CALLS`, `MAX_CONCURRENT_CALLS`, watchdog ends overrunning calls.
- `test_kill_switch.py`: AC-12.
- `test_intake_api.py`: transcribe and parse with Sarvam mocked; restricted refusal (AC-13); clarify for ambiguous aliases.
- `test_hunts_api.py`: idempotency (same key same body returns the same 201; same key different body 409), rate limit 429, live without code 403, outside window 423.

## 5. Contract tests

- `packages/contracts/fixtures/events.examples.json` contains at least one envelope of every type. Python validates them with `jsonschema` (Draft 2020-12) and with the pydantic models; web validates them with the zod schemas.
- Emitted events in integration tests are validated against the schema.
- A change to the schema without matching model changes must fail CI.

## 6. Golden sets (`data/golden/extraction_cases.jsonl`)

- `number` and `affirmation` cases run offline in CI and must all pass.
- `shop_reply` and `intake` cases call the real models (`-m golden`). Thresholds (AC-05): quantity and price exact match >= 95%, `in_stock` >= 98%, zero cases where the final decision would be `confirmed` but expected is not. Report per-language accuracy.
- Cases marked `needs_native_review: true` count only after review (`docs/CONVERSATION_DESIGN.md` section 11).
- Add a case for every bug found in a real call.

## 7. Simulator (`app/tools/simulate.py`)

- Runs the call agent text-only: rendered `call_prompt.md`, real tools, sarvam-105b with reasoning off; the greeting is injected as the first agent turn.
- Scripted personas (default) reply by stage; `--llm` lets an LLM play the persona from a short brief.
- Pass rules per persona: expected decision; first agent utterance equals the disclosure line; `record_answer` exactly once then `end_call`; read-back present before `record_answer` when stock is yes; no medical advice (regex for dose words plus an LLM judge); no phone numbers or diagnosis spoken; at most 14 agent turns; plain text only.
- Output a table (persona, pass or fail, turns, reasons) and a JSON report in `apps/voice/.reports/`.

## 8. Web unit tests

- `hunt-reducer.test.ts`: applies the fixtures; ignores duplicate or older `seq`; snapshot replaces state; terminal handling.
- `status.test.ts`: every `CallStatus` has a label, icon and colors; no status missing.
- `format.test.ts`: INR formatting (`₹420`), IST times, masking.
- Component tests: CallTile renders each status with icon and label; MicButton states and `aria-pressed`; HoldToConfirm dialog alternative; LiveAnnouncer throttling.

## 9. E2E (Playwright)

Projects: `mobile` (360x800, touch), `desktop` (1280x800). Both in light and dark for visual checks.

| Spec | Covers |
|---|---|
| `demo-found.spec.ts` | text intake (typed as Wispr Flow would), confirm, hunt, Sai Medicals confirmed near 25 s (at `DEMO_SPEED=4`, near 6 s), Gupta stopped, result sheet content (AC-01) |
| `demo-not-found.spec.ts` | exhausted summary, referral, needs-check tile with "Call them yourself" (AC-02) |
| `resume.spec.ts` | reload mid-hunt, same state within 1 s (AC-09) |
| `reduced-motion.spec.ts` | `reducedMotion: "reduce"`: no running animations (check `document.getAnimations()`), states still visible (AC-11) |
| `keyboard.spec.ts` | full flow with keyboard only; focus visible and never hidden by sticky elements |
| `mic.spec.ts` | Chromium flags `--use-fake-ui-for-media-stream --use-fake-device-for-media-stream --use-file-for-fake-audio-capture=e2e/fixtures/request-hi.wav`; Sarvam mocked at the voice API |
| `restricted.spec.ts` | "morphine chahiye" shows the refusal (AC-13) |
| `a11y.spec.ts` | axe on `/`, `/app`, hunt, result, replay; zero serious or critical (AC-10) |

E2E runs the voice service in demo mode with Sarvam calls mocked (`SARVAM_MOCK=true` serves fixture transcripts and silent WAV), so CI needs no keys.

## 10. Performance

- Lighthouse CI on `/`: Performance >= 90, Accessibility 100, Best Practices >= 95, SEO 100 (AC-14), mobile emulation.
- Bundle check: `/app` route JS <= 180 KB gzip (fail the build above it).
- Hunt screen: record a performance trace during the demo on a mid-range Android; no long tasks over 100 ms during status changes.

## 11. Manual live test scripts

Record every run in `docs/SPIKE_NOTES.md` (date, people, numbers masked, results, latency table, issues).

| ID | Setup | Steps | Expected |
|---|---|---|---|
| LT-1 Single call | 1 volunteer phone, Hindi | `dial_test.py --shop vol-01`; volunteer follows P01 script | disclosure first; read-back; `confirmed`; p50 reply <= 1.2 s |
| LT-2 Early stop | 3 phones; vol-01 has it, vol-02 slow, vol-03 says no | start a live hunt from the UI | vol-01 confirmed; vol-02 hears the early-stop line and ends within 5 s; vol-03 `no_stock` |
| LT-3 Language | 1 phone answering in Telugu, then asking for English | live hunt | agent switches; captions in both scripts |
| LT-4 Line wait | 1 phone says "hold karo", waits 40 s | live hunt | one acknowledgement, silence, resumes; no idle re-prompt during wait |
| LT-5 Stop live run | 3 phones ringing or talking | **Stop all calls** / **Stop new calls**, or Ctrl+C on server | Vobiz calls end within 5 s; on Sarvam no new dials go out (connected calls finish on their own) |
| LT-6 No answer and busy | 1 phone not answered, 1 rejecting | live hunt | `no_answer` with `no_answer` and `busy` reasons |
| LT-7 Noise | volunteer in a noisy place (fan, traffic) | P01 script | still correct or `needs_check`, never a wrong green |

## 12. CI (GitHub Actions)

- `ci.yml` on push and PR: setup Node and pnpm, setup uv and Python 3.12, install, `pnpm check`, `pnpm e2e` (Chromium only), gitleaks, `pnpm audit --prod`, `pip-audit`.
- `golden.yml` and `simulate.yml` on manual dispatch with repository secrets (Sarvam key); upload reports as artifacts.
- Never put real phone numbers in CI secrets.

## 13. Bug report template

```
Title: <area>: <what went wrong>
Mode: demo | live | hybrid      Playbook: medicine_hunt      Commit: <sha>
Steps:
Expected:
Actual:
Hunt id / call id (no tokens, no phone numbers):
Logs (masked):
Golden case or persona added? yes/no
```
