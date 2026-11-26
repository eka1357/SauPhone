---
name: stage-rehearsal
description: Use before any live demo, judge session or video recording. Runs the preflight checks for live calling, warms caches, verifies fallbacks and prints the stage checklist.
---

# Stage rehearsal preflight

Source of truth: `docs/DEMO_SCRIPT.md` sections 5 and 7, `SECURITY.md` section 13.

## Steps
1. **Config:** print (masked) `APP_MODE`, `LIVE_DIAL_ENABLED`, `PUBLIC_BASE_URL`, `MAX_*` limits, call window, `VERIFIER_PROVIDER`. Confirm the current IST time is inside the window.
2. **Health:** `GET /readyz` locally and on the deployed URL; `GET <PUBLIC_BASE_URL>/healthz` from outside (Twilio must reach it).
3. **Allowlist:** list rows (names and masked numbers) with consent dates; confirm only today's stage volunteers are present and none is `do_not_call`; check today's per-number call counts leave room for the run.
4. **Accounts (ask the human):** Twilio balance and usage alert; Sarvam credits; volunteers ready with their cards.
5. **Warm the TTS cache:** run `uv run --project apps/voice python -m app.tools.warm_cache` (create it if missing: it requests `/api/tts` for each demo scenario's sample read-back and spoken result in hi-IN and en-IN).
6. **Dry runs:** demo "found" and "not_found" at `DEMO_SPEED=1.0`; check timings (found near 25 s) and labels (DEMO badge).
7. **Fallbacks:** open the rehearsal replay `/r/<share_id>`; locate the video file; keep a terminal ready with the kill-switch command (`VOICE_URL` here is a shell variable holding the voice service base URL, for example the value of `PUBLIC_BASE_URL`):
   ```bash
   curl -X POST "$VOICE_URL/api/admin/kill" -H "Authorization: Bearer $ADMIN_TOKEN"
   ```
8. **Kill switch test:** with the human's OK, start a live hunt to one volunteer, run the kill command, confirm the call ends within 5 s, then restart the service to clear the kill flag.
9. **Print** the stage checklist from `docs/DEMO_SCRIPT.md` section 7 with each item marked done or open.
10. **After the session:** remind the human to set `LIVE_DIAL_ENABLED=false` and redeploy.
