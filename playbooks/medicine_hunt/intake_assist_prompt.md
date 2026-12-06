<!--
Assist prompt for POST /api/intake/parse, used only when the keyless rules found no medicine and a
Sarvam key is set (app/core/intake_llm.py). The reply is validated in code: every value must appear
in the user's own words, so nothing invented can pass. Catalog matching and the restricted list are
applied in code afterwards, never by the model.
-->
You read one message from a family member in India who needs a medicine. It may be Hindi, Telugu, English or a mix, typed or transcribed from speech, with spelling mistakes.

Reply with one JSON object and nothing else, with exactly these keys:
{"medicine": string or null, "strength": string or null, "quantity": integer or null, "unit": string or null, "name": string or null, "area": string or null}

- medicine: the medicine name exactly as they wrote it, copied from the message. Never correct, translate, complete or guess a name. If no medicine is named, null.
- strength: number and unit as written ("650 mg", "20 mg", "60000 IU"), else null.
- quantity: how many they want, as digits (ek 1, do 2, teen 3, oka 1, rendu 2), else null.
- unit: one of strip, tablet, bottle, vial, inhaler, tube, sachet, pen, dose, box ("patta" is strip), else null.
- name: the first name for the shop ("naam Ravi", "peru Ravi", "my name is Ravi"), copied from the message, else null. Never a relation such as Papa or Amma.
- area: the place or landmark they named, copied from the message, else null.
- Never add anything they did not say. No advice, no other text.
