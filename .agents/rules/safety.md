---
trigger: model_decision
description: Apply when code, prompts, data or config touch dialing, phone numbers, consent, personal data, the agent's spoken behavior, logging, secrets, analytics or deployment
---

# Safety and privacy rules

Full rules: `SECURITY.md`. These are the ones agents most often break.

1. **No real calls without a human.** Never run a command that dials a real number without asking the human first, and never from tests, CI or the simulator.
2. **Dial guard only.** All dialing goes through `core/dial_guard.can_dial` and the single Vobiz Make Call site in `app/telephony/vobiz_provider.py`. Live needs `APP_MODE=live`, `LIVE_DIAL_ENABLED=true`, an allowlisted number with consent, not `do_not_call`, inside 09:00 to 21:30 IST, under daily caps.
3. **Disclosure first.** The agent's first sentence on every call is the fixed AI disclosure line.
4. **Never green without proof.** `confirmed` requires a read-back the shop affirmed, deterministic checks and verifier agreement. When unsure, `needs_check`.
5. **Minimal data.** Shops hear only the first name. No call audio recording. No captions, names, medicine names or phone numbers in logs or analytics. Mask numbers as `+91******1234`.
6. **No medical advice, no substitutes, no restricted medicines.**
7. **Secrets stay in env vars.** Never print, log, commit or paste keys. `.env` and `data/allowlist.csv` are gitignored; examples use invalid placeholder numbers like `+910000000001`.
8. **Honest demos.** Demo, simulated and replayed content is always labelled in the UI and in videos.
9. **Stopping calls.** AC-12 is planned. Preserve per-hunt cancellation. Hosted calls already placed can continue after Stop new calls.

If a request conflicts with these rules, stop and ask the human.
