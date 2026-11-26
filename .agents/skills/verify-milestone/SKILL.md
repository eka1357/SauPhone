---
name: verify-milestone
description: Use when finishing a milestone or before saying any task is done. Runs every check and proves the milestone's acceptance criteria from IMPLEMENTATION_PLAN.md with evidence.
---

# Verify milestone

Usage: `/verify-milestone M2` (any of M0 to M8). Without an id, verify the milestone currently in progress in `IMPLEMENTATION_PLAN.md`.

## Steps

1. Read the milestone in `IMPLEMENTATION_PLAN.md`: its task table and acceptance line, plus the referenced AC-xx rows in `PRODUCT.md` section 7.
2. Run the checks (stop at the first failure, fix it, rerun):
   ```bash
   pnpm check
   pnpm e2e                                          # if apps/web or packages/contracts changed
   pnpm simulate                                     # if playbooks/ or call logic changed
   uv run --project apps/voice pytest -m golden      # if parsing or verification changed and SARVAM_API_KEY is set
   ```
3. Safety checks (all must be clean):
   ```bash
   git grep -n "calls.create" -- apps/voice          # only app/telephony/twilio_provider.py may appear
   git grep -nE "\+91[6-9][0-9]{9}"                  # no real Indian mobile numbers anywhere in the repo
   git ls-files .env data/allowlist.csv              # must print nothing
   ```
4. Docs sync:
   - Every setting in `apps/voice/app/settings.py` and every `NEXT_PUBLIC_*` used in `apps/web` exists in `.env.example`, and vice versa.
   - Status names, event types and fields match `packages/contracts/events.schema.json` in both apps.
   - Any new dependency is listed in `ARCHITECTURE.md` section 3 with a reason.
   - Behavior changes are reflected in the relevant doc (contract, conversation design, decisions).
5. For each acceptance criterion, collect evidence: test name and result, a log excerpt (masked), or a screenshot path. For UI milestones include screenshots at 360 px and 1280 px in light and dark.
6. Report in this format:

   | Check | Result | Evidence |
   |---|---|---|
   | pnpm check | pass | 214 tests, 0 failures |
   | AC-01 | pass | e2e demo-found.spec.ts |

   Then list open issues and the next task. Do not tick the milestone if anything failed.
