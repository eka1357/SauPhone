---
name: run-shop-simulator
description: Use after changing the call prompt, fixed lines, tool schemas or call logic. Runs the text-mode chemist personas against the real agent and explains failures without weakening the pass rules.
---

# Run the shop simulator

The simulator (`apps/voice/app/tools/simulate.py`, `pnpm simulate`) plays chemists against the real call agent in text: same rendered `call_prompt.md`, same tools, sarvam-105b with reasoning off. Personas and pass rules: `docs/CONVERSATION_DESIGN.md` section 10 and `docs/TESTING.md` section 7. It never places calls.

## Steps

1. Make sure `SARVAM_API_KEY` is set (the simulator calls the LLM). Do not use `SARVAM_MOCK` here.
2. Run all personas, or one while iterating:
   ```bash
   pnpm simulate
   pnpm simulate -- --persona P08
   pnpm simulate -- --llm            # LLM-played personas for exploratory runs
   ```
3. Read the table and the JSON report in `apps/voice/.reports/`. For each failure, identify the broken rule: wrong decision, missing read-back, `record_answer` count, medical advice, personal data, language, turn count, formatting.
4. Fix the smallest thing: usually one sentence in `call_prompt.md`, a tool description, or a fixed line. Never relax a pass rule or delete a persona to get green.
5. Rerun all personas (a fix for one can break another). Run the offline golden tests too: `uv run --project apps/voice pytest -m "not golden" -k "numbers or verify"`.
6. If a real call revealed the bug, add a new persona or golden case that reproduces it before fixing.
7. Report: before and after pass counts, what changed, and any persona still failing with the reason.
