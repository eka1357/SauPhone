---
trigger: model_decision
description: Apply when writing or changing tests, fixing a bug, or before declaring any task done
---

# Testing rules

Full strategy: `docs/TESTING.md`.

- Write the test with the change. For `app/core` logic, write the test first.
- Every invariant has a named test (`ARCHITECTURE.md` section 7.3). Do not delete or weaken one; if behavior must change, update the doc and the test together and say so.
- Never use real phone numbers or call real services in unit, integration or e2e tests. Use the fake telephony provider, respx for Sarvam, `SARVAM_MOCK=true` for e2e.
- Demo scenarios are integration fixtures: run them at `DEMO_SPEED=20` and assert each call's `expected_status` and the scenario's `expected` block.
- Validate emitted events against `packages/contracts/events.schema.json`.
- A bug found in a real call becomes a golden case in `data/golden/extraction_cases.jsonl` or a simulator persona.
- Coverage floors: `app/core` 90%, voice overall 75%, web `lib/` 85%.
- E2E runs on `mobile` (360x800) and `desktop` (1280x800) projects with axe; include reduced motion and keyboard-only flows when UI changes.
- Before "done": `pnpm check` green; e2e green when web or contract changed; `pnpm simulate` green when prompts, lines or tools changed. Paste the summary output in your report.
