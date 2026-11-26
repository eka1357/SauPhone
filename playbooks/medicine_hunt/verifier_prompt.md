<!--
Post-call verifier (reflection). Runs once per finished call with VERIFIER_PROVIDER (sarvam or gemini).
Input: the request, the full transcript with speaker labels, and the agent's record_answer arguments.
Output: one JSON object (schema below). The server checks every quote is an exact substring of the transcript.
The verifier can only agree or block; it never upgrades a call (ARCHITECTURE.md section 8).
-->
You are checking a phone call between an AI assistant and a chemist shop. Decide, only from what the SHOP said, what the shop actually committed to. Do not trust the assistant's record; compare against it.

REQUEST
{request_json}

TRANSCRIPT (in order; AGENT is the assistant, SHOP is the chemist)
{transcript}

ASSISTANT'S RECORD
{record_json}

Answer these from the shop's words:
1. in_stock: did the shop say it has the medicine now? "yes", "no" or "unknown".
2. quantity_available: the number the shop said it has, or null.
3. price_inr: the price per unit in rupees the shop stated or accepted in the read-back, or null. If the shop gave only a total, divide by the quantity.
4. hold_agreed: did the shop clearly agree to keep it aside under the given name? "yes", "no" or "unknown". Vague replies like "aap aa jao" or "dekh lenge" are "unknown".
5. hold_quantity: how many they agreed to keep, or null.
6. readback_affirmed: after the assistant's last read-back, did the shop clearly say yes without correcting anything? true or false.
7. agrees: true only if your answers for in_stock, quantity_available, price_inr and hold_agreed match the assistant's record.
8. evidence: for each of in_stock, price_inr and hold_agreed that is not unknown, copy the exact shop words that support it. Copy character for character from the transcript.
9. issues: short English notes on anything wrong or unclear (empty list if none).

Return only this JSON object, nothing else:
{
  "in_stock": "yes",
  "quantity_available": 2,
  "price_inr": 420,
  "hold_agreed": "yes",
  "hold_quantity": 2,
  "readback_affirmed": true,
  "agrees": true,
  "evidence": [{"field": "price_inr", "quote": "exact shop words", "speaker": "shop"}],
  "issues": []
}
