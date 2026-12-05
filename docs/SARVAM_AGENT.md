# Sarvam Voice Agent: "Sau Phone shop caller"

Used only with `CALL_BACKEND=sarvam` (ADR-021). The agent already exists in our Sarvam Voice Agents workspace and is configured in the Sarvam dashboard; this file records the contract between it and our code. We do not create or edit the agent from code.

## How a call runs

1. The hunt picks a shop and the dial guard allows it (`can_dial` in hybrid, `can_dial_nearby` in nearby-live). INV-1 is unchanged.
2. `app/telephony/sarvam_va_provider.py` (the only file that calls the Sarvam outbounds endpoint) sends `POST https://apps.sarvam.ai/api/outbounds/v1/orgs/{SARVAM_VA_ORG_ID}/workspaces/{SARVAM_VA_WORKSPACE_ID}/outbounds` with `X-API-Key: SARVAM_VA_API_KEY`. The reply is `{"attempt_id": ...}`; we keep it.
3. The tile shows **Dialing**, then **Talking** with a timer (estimated: Sarvam sends nothing while the call runs).
4. When the call ends, Sarvam posts the result to `PUBLIC_BASE_URL/sarvam/webhook`. We check our signature, emit the transcript as captions, build the record from the agent's output variables and run the unchanged `decide()` (INV-3).

No `initial_bot_message` is sent. The agent's own configured opening must say it is an AI assistant and ask for consent (INV-2); keep it in step with `consent_opening` in `playbooks/medicine_hunt/lines.yaml`.

## Request body

```json
{
  "app_config": {
    "app_id": "SARVAM_VA_APP_ID",
    "app_version": 2,
    "app_type": "agent",
    "connection_config": {"connection_id": "SARVAM_VA_CONNECTION_ID", "agent_phone_number": "SARVAM_VA_AGENT_NUMBER"},
    "agent_variables": {"medicine": "...", "strength": "...", "quantity": "2", "unit": "vial", "area": "...",
                        "customer_first_name": "Ananya", "allow_holds": "false", "shop_name": "..."},
    "app_overrides": {"initial_language_name": "Telugu"}
  },
  "user_config": {"user_phone_number": "+91..."},
  "webhook_config": {"url": "PUBLIC_BASE_URL/sarvam/webhook",
                     "metadata": {"hunt_id": "...", "call_id": "...", "sig": "..."}}
}
```

`app_version` is sent as a number when it is all digits. `sig = HMAC-SHA256(APP_SECRET, hunt_id + ":" + call_id)` in hex.

## Input variables (all strings)

| Variable | Meaning |
|---|---|
| `medicine` | Display name of the medicine ("Cisplatin") |
| `strength` | Strength as said by the requester ("50 mg"), may be empty |
| `quantity` | How many units are needed ("2") |
| `unit` | Unit ("vial", "strip", "tablet"), may be empty |
| `area` | Area label the user gave or was located in |
| `customer_first_name` | Requester's first name only (INV-5) |
| `allow_holds` | `"true"` or `"false"` (`ALLOW_HOLDS`; hybrid always `"true"`). With `"false"` the agent must not ask for a hold |
| `shop_name` | Shop name shown on the tile |

`app_overrides.initial_language_name` is one of Hindi, Telugu, Kannada or English, from the shop's call language.

## Output variables (`final_agent_variables`)

The agent sets these during the call. Sarvam returns them as strings; `app/workers/sarvam.py` coerces them safely (`"true"`/`"yes"`/`"1"` and `"false"`/`"no"`/`"0"`; numbers like `"4"`, `"Rs 450"`, `"₹1,200"`, `"4.0"`; anything else is treated as unknown, never guessed).

| Variable | Type | Used for |
|---|---|---|
| `consent_given` | bool | Only an explicit `true` lets the call's answer count. `false`: tile **Declined**, number goes on the do-not-call list. Missing, blank or unclear: tile **No consent**. In both cases every stock, price and hold field is discarded (the transcript is still shown) |
| `opted_out` | bool | `true`: same as declined, even after a yes (late opt-out): do-not-call, fields discarded |
| `in_stock` | bool | `in_stock` yes / no / unknown |
| `quantity_available` | int | Quantity checked against the read-back |
| `price_inr` | int | Price checked against the read-back |
| `hold_agreed` | bool | Only kept when `allow_holds` is true |
| `hold_quantity` | int | Only kept when `allow_holds` is true |
| `readback_text` | string | The agent's read-back sentence |
| `readback_confirmed` | bool | The agent's own view; never enough on its own |
| `hold_until_text` | string, optional | Kept when holds are on |
| `alternative_shop` | string, optional | Another shop or area the shop suggested ("Punjagutta"). Shown on the tile and under "Shops suggested trying" |

When `alternative_shop` is empty, the shop's own turns are read for a suggestion ("At Punjagutta, madam", "Try Apollo Pharmacy on Tilak Road", "You will get it at Medplus Ameerpet"), only for capitalised names and only when the shop did not say it has the medicine.

## Webhook handling

- `status`: `connected` (result follows), `no_answer` (tile **No answer**), `busy` (No answer, reason `busy`), `failed` and anything else (tile **Failed**).
- Bad or missing `sig`: `403`. Unknown call: `{"status": "unknown_call"}`. A repeat delivery of the same `attempt_id`: `{"status": "duplicate"}`, nothing changes.
- Transcript turns (`interaction_transcript`, `role` agent or user, `en_text`) become captions in order: agent as agent, user as shop.
- Read-back proof: if `readback_text` is not word for word an agent caption (the agent often paraphrases it in its variables), we use the last agent caption that contains both the price and the quantity as the read-back, and the first shop turn after it as the reply. The shop must still affirm it and the numbers must match the record, otherwise the call is **Needs check**. Nothing is green without that evidence.
- The webhook payload is never logged.

## Early stop

Sarvam's instant outbound API has a create endpoint only; there is no API to end a running call. When the need is covered, ringing and queued tiles are closed as stopped and no new calls are placed, but calls already connected run to their natural end. Their late webhook is still accepted so a refusal reaches the do-not-call list, and the concurrency slot is released only then.
