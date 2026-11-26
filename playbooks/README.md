# Playbooks

A playbook is everything use-case specific that the calling engine needs. The engine (`apps/voice`) is generic: intake, planning, parallel calls, early stop, verification, events and the UI all read the playbook. This is how Sau Phone can be pointed at a new problem (for example the Round 2 statement) in hours instead of days (ADR-015).

## Folder contract

```
playbooks/<id>/
  playbook.yaml        id, title, languages, file map, request fields and defaults, call limits, decision rule, early stop rule, UI labels
  intake_prompt.md     system prompt for parsing the user's words with the set_request tool
  call_prompt.md       system prompt for one call; only this call's facts
  verifier_prompt.md   post-call reflection prompt; JSON output with exact evidence quotes
  lines.yaml           fixed spoken lines (agent and user), unit and form words, per language
  tools.json           function schemas: call_tools and intake_tools
```

Plus, outside the folder: a demo scenario per outcome in `data/demo/<id>.<scenario>.json`, demo parties in `data/`, and golden test cases in `data/golden/`.

## Rules

- `<id>` is snake_case and matches `playbook.yaml: id` and the `playbook` field in API requests and events.
- Placeholders are `{snake_case}`. `app/playbooks/loader.py` replaces only known keys with a regex renderer and fails loudly on a missing key. Never use Python `str.format` (JSON braces in prompts would break).
- Safety-critical sentences (AI disclosure, early stop, goodbye) are fixed lines in `lines.yaml`, never generated (ADR-016, INV-2).
- Prompts stay short: they are on the latency path. Facts for one call only.
- The loader validates on startup: all files exist, every language in `languages` has every agent line, tools parse as JSON Schema, scenarios reference existing parties. The service refuses to start on a broken playbook.
- Every change to a prompt, line or tool must pass `pnpm simulate` and the golden tests.

## Adding a playbook (use the `/adapt-playbook` skill)

1. Write a one-paragraph brief: who calls whom, what we need to learn, what counts as success, what must never happen.
2. Copy `medicine_hunt/` to `playbooks/<new_id>/`.
3. Edit `playbook.yaml`: request fields, required ones, clarify order, limits, success and early-stop rule, UI labels.
4. Rewrite `call_prompt.md` goal and steps; keep the "rules you must never break" section and adapt it.
5. Rewrite agent lines in `lines.yaml` for each language; keep the disclosure in the first sentence.
6. Adjust `tools.json`: keep `wait_on_line`, `switch_language`, `end_call`; change `record_answer` fields to what this use case must capture. Update `CallResult` handling only if new fields are needed (contract change: see `docs/API_CONTRACT.md` section 5).
7. Create `data/demo/<new_id>.found.json` and `<new_id>.not_found.json` (copy the medicine ones and edit).
8. Add 10 or more golden cases and 6 or more simulator personas.
9. Run `pnpm check`, `pnpm simulate`, then the demo in the browser.

If the new use case does not fit "call many parties and stop when the need is covered", record that in `docs/DECISIONS.md` before bending the engine.
