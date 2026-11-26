---
name: adapt-playbook
description: Use when the Round 2 problem statement arrives or a new phone-calling use case is needed. Turns a brief into a new playbook folder, demo scenarios, tests and UI labels on the existing engine, without breaking safety invariants.
---

# Adapt the engine to a new use case

Background: `playbooks/README.md`, `IMPLEMENTATION_PLAN.md` section 4 (Round 2 protocol), ADR-015.

## Inputs to collect first (ask the human if missing)
- The statement text (save verbatim in `docs/ROUND2.md`), submission format and deadline.
- Who calls whom, what must be learned on each call, what counts as success, when to stop early, what must never happen.
- Languages and the demo story in 6 steps.

## Steps
1. Classify fit (A direct, B partial, C none) and write a new ADR in `docs/DECISIONS.md`. For B or C, stop after step 2 and propose a plan instead of forcing a playbook.
2. Write the one-paragraph brief at the top of `docs/ROUND2.md`.
3. Copy `playbooks/medicine_hunt/` to `playbooks/<new_id>/` (snake_case id).
4. `playbook.yaml`: id, title, languages, request fields and required ones, clarify order, limits, decision rule, early-stop rule, UI labels, file map.
5. `call_prompt.md`: new goal and step order; adapt but keep "rules you must never break" (AI disclosure, truthfulness, no advice outside scope, minimal personal data, record only what was said).
6. `lines.yaml`: new greeting with the disclosure in the first sentence for every language; keep line keys the engine uses (`greeting`, `robot_answer`, `line_wait_ack`, `line_wait_check`, `early_stop`, `goodbye`, `unclear`, `wrong_number`, `wrap_up`) plus any new ones.
7. `tools.json`: keep `wait_on_line`, `switch_language`, `end_call`; redefine `record_answer` fields. If `CallResult` must change, follow the contract change rule in `docs/API_CONTRACT.md` section 5 (schema, models, zod, fixtures, docs in one change).
8. `intake_prompt.md` and the `set_request` tool for the new request fields.
9. Demo data: parties file plus `data/demo/<new_id>.found.json` and `<new_id>.not_found.json`, each with `expected` blocks; evidence quotes must be exact substrings of captions.
10. Tests: at least 10 golden cases and 6 simulator personas (include nosy, hostile and off-topic personas).
11. UI: labels come from the playbook; add copy keys in `apps/web/src/content/*.ts` only for new UI text.
12. Run `pnpm check`, `pnpm simulate`, the demo in the browser, then `/verify-milestone`.

## Never
- Remove the AI disclosure, the dial guard, the read-back requirement or the demo labelling.
- Hardcode use-case text in Python or React components.
