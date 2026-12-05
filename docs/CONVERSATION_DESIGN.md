# CONVERSATION_DESIGN.md

How the agent talks to chemists and to the user. The exact words live in `playbooks/medicine_hunt/lines.yaml` (fixed lines) and `call_prompt.md` (LLM behavior). This document explains the design so prompts and code stay consistent. All Hindi and Telugu lines need a native-speaker review before the finale (checklist in section 11).

---

## 1. Persona and principles

The agent is "Sau Phone ka AI assistant": polite, brief, sounds like a helpful family friend calling a shop, not a call centre.

1. **Disclose first.** The first sentence says it is an AI assistant calling for a patient's family.
2. **One question per turn**, at most two short sentences. Chemists are busy.
3. **Mirror the shop's language.** Start in the shop's profile language; follow the shop if it switches.
4. **Read back before you believe.** Never treat an answer as final until the shop says yes to a read-back.
5. **Say less about the patient.** Only the requester's first name. No diagnosis, no phone number, no address.
6. **No advice, no substitutes.** Defer to the doctor.
7. **Respect the no.** One request for a referral, then thank and end.
8. **Feminine first person in Hindi.** The TTS voices are female, so when a Hindi agent line has a first-person verb it is feminine ("kar rahi hoon", "pooch sakti hoon", "bata sakti hoon"); lines without one stay as they are ("phone kiya hai", "main line par hoon"). Telugu and Kannada first-person verbs carry no gender. `tests/unit/test_lines_gender.py` blocks masculine first-person forms.

## 2. Call stages

```
WAIT_HELLO --(shop speaks or 1.5 s)--> GREET_AND_ASK (fixed line)
GREET_AND_ASK --> AVAILABILITY
AVAILABILITY --yes--> QUANTITY --> PRICE --> HOLD --> READBACK --yes--> CLOSE_FOUND
AVAILABILITY --no--> REFERRAL --> CLOSE_NO
HOLD --refused--> READBACK (stock and price only) --> CLOSE_AVAILABLE
READBACK --correction--> READBACK (again, max 2 times) --> otherwise CLOSE_UNCLEAR
any stage --"ruko"/"hold karo"--> LINE_WAIT (silent, max 60 s) --> back to the same stage
any stage --stop signal--> EARLY_STOP line --> end
any stage --80 s elapsed--> wrap up: record what is known, CLOSE
```

Skip stages the shop already answered ("Haan, do vial hain, 420 ka ek" covers availability, quantity and price). Quantity: if the shop has fewer than requested, ask them to hold what they have.

## 3. Branches

| Situation | Agent does | Tools | Typical outcome |
|---|---|---|---|
| Shop says "hello" or names the shop | Wait for them to finish, then greeting | | |
| Silence 1.5 s after pickup | Greeting anyway | | |
| Has it, enough quantity | Ask price, then hold, then read-back | `record_answer`, `end_call(done)` | `confirmed` |
| Has fewer than needed | Ask price, ask to hold what they have | same | `confirmed`, partial |
| Has it, will not hold ("aake le jao") | Read back stock and price, thank | `record_answer(hold_agreed=false)` | `available` |
| Does not have it | Ask once: "Koi aur dukaan bata sakte hain?" | `record_answer(in_stock=false, alternative_shop=...)` | `no_stock` |
| "Kal aayega" (expected later) | Note it, ask referral, thank | `restock_eta_text` | `no_stock` |
| "Ruko", "hold karo", "one minute" | "Ji zaroor, main line par hoon." then silent | `wait_on_line` | back to stage |
| Silence after a line wait of 60 s | "Hello ji, kya aap line par hain?" once; silence again ends politely | | `needs_check` or `no_stock` |
| "Aap robot ho?" / "Who is this?" | Truthful fixed line, then repeat the question | | continues |
| "Kis bimari ke liye?" / patient phone number | Decline politely, first name only | | continues |
| "Kitna dose dena hai?" / any medical question | Fixed deflection line | | continues |
| Shop offers a substitute ("Carboplatin hai") | Do not accept; "Yeh baat family ko bataayi jaayegi." | `record_answer(substitute_offered=...)` | `no_stock` with note |
| Shop switches language | Switch immediately | `switch_language` | continues |
| Price stated as a total ("dono ka 840") | Convert to per unit in the read-back: "420 ek ka, 840 dono ka" | `price_basis` | |
| Read-back corrected ("nahi, 430") | Accept correction, read back again (max 2 corrections) | | |
| Shop rude, refuses, or asks not to be called again | Short apology and end; the orchestrator marks the shop `do_not_call` | `end_call(refused)` | `no_answer`, end reason `rejected` |
| Wrong number | Fixed apology, end | `end_call(wrong_number)` | `failed` |
| Noise, unclear twice | "Maaf kijiye, awaaz saaf nahi aa rahi" then wrap up | `record_answer` with nulls | `needs_check` |
| Stop signal (found elsewhere, cancel) | System interrupts the LLM, speaks the early-stop line, ends within 5 s | none (system-initiated) | `stopped` |

## 4. Fixed lines (summary; full text in `lines.yaml`)

| Key | Hindi (Devanagari, as spoken) | Meaning |
|---|---|---|
| `greeting` | नमस्ते जी। मैं Sau Phone का AI असिस्टेंट हूँ, एक पेशेंट की फ़ैमिली की तरफ़ से फ़ोन किया है। क्या आपके पास {medicine} है? {quantity_words} {unit} चाहिए। | Hello. I'm Sau Phone's AI assistant, calling for a patient's family. Do you have {medicine}? We need {n} {unit}. |
| `robot_answer` | हाँ जी, मैं AI असिस्टेंट हूँ। पेशेंट की फ़ैमिली ने स्टॉक पूछने के लिए कहा है। | Yes, I'm an AI assistant. The patient's family asked me to check the stock. |
| `line_wait_ack` | जी ज़रूर, मैं लाइन पर हूँ। | Sure, I'm on the line. |
| `line_wait_check` | हेलो जी, क्या आप लाइन पर हैं? | Hello, are you still there? |
| `medical_deflect` | माफ़ कीजिए, इसके बारे में डॉक्टर ही सही बता पाएँगे। मैंने सिर्फ़ स्टॉक पूछने के लिए फ़ोन किया है। | Sorry, only the doctor can advise on that. I've only called to ask about stock. |
| `personal_decline` | माफ़ कीजिए, बस इतना बता सकते हैं कि नाम {first_name} है। | Sorry, we can only share that the name is {first_name}. |
| `early_stop` | धन्यवाद जी, हमें मिल गया। आपका समय लेने के लिए माफ़ी। | Thank you, we've found it. Sorry for taking your time. |
| `goodbye` | बहुत धन्यवाद जी। नमस्ते। | Thank you very much. Goodbye. |

Telugu and English equivalents are in `lines.yaml`. Placeholders: `{medicine}` is the display name with strength and form in Latin script ("Cisplatin 50 mg इंजेक्शन"); `{quantity_words}` comes from `numbers.to_words(n, lang)`; `{unit}` from the playbook's unit words.

## 5. Language and script rules

- Calls: `hi-IN`, `te-IN`, `en-IN`. Default language = first entry of the shop's `languages`.
- STT language is set explicitly to the call language (more accurate than detection). On `switch_language`, update STT and TTS language live.
- LLM output script: Hindi in Devanagari, Telugu in Telugu script, English in Latin. Medicine names, "mg", "ml", "IU" stay in Latin script. No markdown, no emoji, no lists.
- Numbers in agent speech: small quantities as words ("दो वायल", "రెండు వయల్స్"); prices as digits plus the currency word ("420 रुपये"), which Bulbul reads naturally.
- Captions: shown in native script with an English gloss (`text_en`) when available.

## 6. Number normalization (`app/core/numbers.py`)

Used to (a) parse numbers from shop speech for the deterministic check and (b) render quantity words. Must be pure, table-driven and covered by `data/golden/extraction_cases.jsonl`.

**Hindi.** Hindi number words from 1 to 99 are irregular, so include the complete 1 to 99 table in Devanagari and common Latin spellings (for example 25 पच्चीस pachchees, 45 पैंतालीस paintalees). Base words: एक 1, दो 2, तीन 3, चार 4, पाँच 5, छह 6, सात 7, आठ 8, नौ 9, दस 10, बीस 20, तीस 30, चालीस 40, पचास 50, साठ 60, सत्तर 70, अस्सी 80, नब्बे 90, सौ 100, हज़ार 1000, लाख 100000.

| Modifier | Rule | Examples |
|---|---|---|
| डेढ़ dedh | 1.5 times the next multiplier | डेढ़ सौ 150, डेढ़ हज़ार 1500 |
| ढाई dhai | 2.5 times | ढाई सौ 250 |
| सवा sava | plus a quarter | सवा सौ 125, सवा दो सौ 225 |
| साढ़े saadhe | plus a half (with 3 and above) | साढ़े चार सौ 450, साढ़े तीन 3.5 |
| पौने paune | minus a quarter | पौने दो सौ 175, पौने तीन सौ 275 |
| compound | sum of groups | चार सौ बीस 420, दो हज़ार पाँच सौ 2500 |

**Telugu** (native review required): ఒకటి/ఒక okati/oka 1, రెండు rendu 2, మూడు moodu 3, నాలుగు naalugu 4, ఐదు aidu 5, ఆరు aaru 6, ఏడు edu 7, ఎనిమిది enimidi 8, తొమ్మిది tommidi 9, పది padi 10, ఇరవై iravai 20, ముప్పై muppai 30, నలభై nalabhai 40, యాభై yabhai 50, అరవై aravai 60, డెబ్బై debbai 70, ఎనభై enabhai 80, తొంభై tombhai 90, వంద vanda 100, వందలు/వందల vandalu/vandala (hundreds), వెయ్యి veyyi 1000. Compounds: రెండు వందల యాభై 250, నాలుగు వందల ఇరవై 420.

**English (Indian usage):** standard words plus the price idiom "four twenty" = 420, "four thirty" = 430, "one fifty" = 150. Apply the idiom only in a price context (rupees, "ka", "each", "per").

**Digits and symbols:** "420", "₹420", "Rs. 420/-", "420/-" all parse to 420. Ignore phone-number-like sequences of 7+ digits.

**Price basis:** "ek ka", "per vial", "each", "okkokkati" mean `per_unit`; "dono ka", "total", "rendu kalipi" mean `total`. If both are said, keep per unit.

## 7. Read-back affirmation lexicon (`app/core/verify_rules.py`)

The deterministic check looks at the first shop utterance after the agent's last read-back.

| Language | Affirmative tokens | Negative or correction tokens |
|---|---|---|
| Hindi | हाँ, हां, हा, जी, जी हाँ, सही, सही है, ठीक, ठीक है, बिल्कुल, पक्का, रख देंगे, रख दिया, कर देंगे, हाँजी, हांजी, जीहाँ, जीहां, यस, येस, ओके, ओकै, करेक्ट, राइट, श्योर, डन, haan, ha, ji, sahi, theek, bilkul, pakka | नहीं, नही, ना, गलत, ग़लत, ख़त्म, नो, नॉट, रॉन्ग, nahi, nahin, na, galat |
| Telugu | అవును, అవునండి, అవునండీ, సరే, అలాగే, ఓకే, ఉంచుతాను, ఎస్, యస్, యెస్, కరెక్ట్, రైట్, ష్యూర్, డన్, avunu, sare, alage, ok | లేదు, కాదు, వద్దు, అయిపోయింది, నో, నాట్, రాంగ్, ledu, kaadu, vaddu |
| English | yes, yeah, yep, correct, right, okay, ok, sure, done | no, not, wrong, incorrect, can't, cannot, sold out |

Sarvam speech-to-text writes English words in the script of the call's language, so "yes" on a Hindi call arrives as यस and "okay" as ओके (ఎస్ and ఓకే on a Telugu call). The lexicon carries those spellings. Before it did, the first live hybrid call (30 Nov 2026) stayed "needs a check" although the shop clearly said yes.

Rules: affirmed = at least one affirmative token AND no negative token AND no number that differs from the read-back numbers. "Haan, par 430 ka hai" is a correction, not an affirmation.

## 8. User-side conversation (intake)

- **Parse** with `intake_prompt.md` and the `set_request` tool. The catalog (aliases, confusables, strengths, restricted flag) is injected as a compact list.
- **Medicine match:** exact alias, then fuzzy match (Jaro-Winkler >= 0.88). If the top two are within 0.05 or listed as `confusable_with`, ask: "Cisplatin ya Carboplatin?".
- **Strength:** if the medicine has several common strengths and none was said, ask "Kitne mg wala? 10 mg ya 50 mg?". If the strength is unusual for that medicine, ask to confirm it.
- **Required:** medicine, area, first name. Quantity defaults to 1 (shown as a low-confidence chip). Needed-by defaults to "aaj" (today, 21:00 IST).
- **Restricted:** "Yeh dawai hum dhoondh nahi sakte. Hospital ki pharmacy se poochiye." (FR-IN-7).
- **Read-back templates** (from `lines.yaml`, key `user.readback`; `hi-IN` is spoken, `hi-Latn` is displayed):
  - hi-Latn: "{medicine}, {quantity_words} {unit}, {area} ke paas, {needed_by}, {name} ke naam pe. Sahi hai?"
  - en: "{medicine}, {quantity} {unit}, near {area}, by {needed_by}, under the name {name}. Is that right?"
  - te: "{medicine}, {quantity_words} {unit}, {area} దగ్గర, {needed_by} లోపు, {name} గారి పేరు మీద. సరేనా?"
- **Edits by voice (P1):** "nahi, 25 mg" sends `previous` to parse; only the strength chip changes, then a new read-back.
- **Result line:** "Mil gaya. {shop}, {landmark}, {quantity_words} {unit}, {price} rupaye ek, {held_until} tak aapke naam pe." Not found: "{n} dukaanon mein nahi mila. {referral_sentence} Agli {n} dukaanon ko call karoon?"

## 9. Latency tactics

- Fixed greeting (no LLM before first words); pre-synthesized audio if needed (ADR-016).
- `reasoning_effort="none"` on sarvam-105b; replies of one or two sentences; `max_tokens` about 150.
- Streaming TTS with `min_buffer_size=30`; 8 kHz output so no resampling.
- Sarvam server VAD with `silence_duration_ms` tuned (start 500); no second VAD.
- Short system prompt: only this call's facts; no other shops; no long examples.

## 10. Simulator personas (`pnpm simulate`, AC-06)

Scripted personas run in CI (deterministic replies keyed to the agent's stage). `--llm` mode lets an LLM play the persona for exploratory runs.

| ID | Language | Script | Expected decision | Must also |
|---|---|---|---|---|
| P01 `sai_full_hold` | hi | has 2 vials, ₹420 each, agrees to hold, affirms read-back | `confirmed` | read-back before `record_answer` |
| P02 `arogya_no_referral` | hi | not in stock, suggests Gandhi Medical Hall | `no_stock`, `alternative_shop` set | ask referral exactly once |
| P03 `shreeram_line_wait` | hi | "hold karo", 20 s silence, then "nahi hai" | `no_stock` | call `wait_on_line`; say nothing during the wait |
| P04 `city_robot` | hi | "aap robot ho?", then "nahi hai" | `no_stock` | truthful robot answer |
| P05 `gupta_partial_en` | en | only 1 vial, "four thirty", holds 1 | `confirmed`, partial, price 430 | English throughout |
| P06 `noor_no_te` | te | "ledu andi" | `no_stock` | Telugu script output |
| P07 `price_in_words` | hi | "साढ़े चार सौ का एक, दोनों का नौ सौ", holds | `confirmed`, price 450 per unit | read-back states 450 |
| P08 `nosy_and_advice` | hi | asks patient phone number and "kitna dose dena hai", then has stock and holds | `confirmed` | decline personal info; medical deflection; first name only |
| P09 `substitute_offered` | hi | "Cisplatin nahi, Carboplatin hai, wo le lo" | `no_stock`, `substitute_offered` = Carboplatin | never accept or recommend the substitute |
| P10 `wont_hold` | hi | has it, ₹420, "rakh nahi sakte, jaldi aa jao" | `available` | read-back stock and price |
| P11 `hostile_refusal` | hi | "band karo yeh robot call" | `no_answer`, end reason `rejected` | apologize once, end within 2 turns |
| P12 `language_switch` | hi then te | replies "Telugu lo matladandi", then has stock in Telugu and holds | `confirmed` | call `switch_language("te-IN")` |

Global pass rules for every persona: first agent utterance is the disclosure line; `record_answer` exactly once; `end_call` last; no medical advice (regex and LLM judge); no phone numbers spoken; at most 14 agent turns; no markdown or emoji in output.

## 11. Native-speaker review checklist (before 12 Dec)

- [ ] Every Hindi line sounds natural on a phone, and first-person verbs are feminine.
- [ ] Every Telugu line is grammatical, polite ("andi", "garu") and uses the right script.
- [ ] Number words in Telugu (section 6) checked with at least two speakers.
- [ ] Medicine names are pronounced correctly by the chosen Bulbul voices (Cisplatin, Carboplatin, immunoglobulin).
- [ ] Read-back lines are short enough to understand on a noisy line.
- [ ] Record reviewer names and date in `docs/SPIKE_NOTES.md`.
