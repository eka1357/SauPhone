---
trigger: glob
globs: "playbooks/**"
description: Rules for playbook prompts, fixed spoken lines and tool schemas
---

# Playbook rules (playbooks/)

Read `playbooks/README.md` and `docs/CONVERSATION_DESIGN.md` first.

- Safety-critical sentences (AI disclosure, early stop, goodbye, medical deflection) are fixed lines in `lines.yaml`. The disclosure stays in the first sentence of `agent.greeting` for every language.
- Hindi agent lines are gender-neutral ("phone kiya hai", "main line par hoon", "confirm kar loon"). Hindi speech in Devanagari, Telugu in Telugu script; medicine names, mg, ml and IU in Latin script. No em dashes, no emoji, no markdown in spoken text.
- Placeholders are `{snake_case}` and must exist in the loader's known keys; the loader fails on unknown or missing ones. Do not use Python `str.format` semantics.
- Prompts are on the latency path: keep them short and limited to one call's facts. Never add phone numbers, diagnoses or other shops to a prompt.
- Keep the "rules you must never break" section in `call_prompt.md`. Never weaken it to pass a test.
- Tool schemas: string enums (`yes`, `no`, `unknown`) instead of nullable booleans; optional fields omitted when unknown; `record_answer` exactly once, `end_call` last.
- New or changed Hindi or Telugu lines get a `needs native review` note in the PR and an entry in `docs/SPIKE_NOTES.md` section 7 once reviewed.
- After any change here: `pnpm simulate` (all personas) and the offline golden tests must pass; update `docs/CONVERSATION_DESIGN.md` if behavior changed.
