# DEMO_SCRIPT.md

Scripts for the Round 2 video and the finale, the fallback ladder, volunteer cards, Q&A prep and the stage checklist. Adjust timings once the official formats are known (`docs/ROUND2.md`).

Honesty rules (INV-8): label demo, simulated and replayed content on screen and out loud. Real calls go only to consenting volunteers. Never present a replay as live.

---

## 1. The story in one breath

"Ravi's father needs Cisplatin by tomorrow morning. The hospital is out. Today Ravi calls shop after shop for hours. With Sau Phone he says it once. Eight chemists are called at the same time, each in their own language, and in about thirty seconds Ravi hears: Sai Medicals has two vials, 420 rupees each, kept in your name till 9 am."

## 2. Round 2 video (target 2:30 to 3:00)

| Time | Screen | Voice-over (short) |
|---|---|---|
| 0:00 | Black title, then a phone call log scrolling (made in Jitter) | "When a medicine is scarce, families find it the only way they can: phoning shop after shop." |
| 0:12 | App home, dark theme. Press the mic, say the request (or show Wispr Flow typing it into the text box) | "With Sau Phone you say it once, in your own words." |
| 0:25 | Chips and read-back playing | "It repeats it back, so nothing is misheard." |
| 0:35 | Hunt grid: 8 tiles ringing, radar sweep; DEMO badge visible | "Then it calls eight nearby chemists at the same time. This part is our demo mode with simulated shops." |
| 0:50 | Zoom on City Chemist: "Aap robot ho kya?" and the truthful answer | "Its first sentence says it is an AI. Asked again, it tells the truth." |
| 1:00 | Zoom on Shree Ram: line-wait countdown; Noor Pharmacy in Telugu with English gloss | "It waits when asked to hold, and speaks each shop's language." |
| 1:12 | Sai Medicals turns green; others stop; Gupta hears the early-stop line | "The moment one shop confirms, the others are thanked and the calls end." |
| 1:22 | Result sheet; spoken result plays | "And Ravi hears exactly where to go." |
| 1:35 | Split screen: laptop plus a volunteer's phone ringing. Caption: "Real call to a consenting team member" | "This is a real phone call from an Indian number, through Vobiz and Sarvam's Indian-language models." (play 20 s of the live call) |
| 2:05 | Not-found scenario: amber "Check" tile and referral | "If anything is unclear, it never shows green. It says check." |
| 2:20 | Architecture slide (one diagram) and safety list | "Disclosure first, first name only, no medical advice, consenting numbers only." |
| 2:35 | Playbook folder and Round 2 adaptation (if relevant) | "The engine is a playbook. Today it finds medicines; the same engine can call blood donors or hospitals." |
| 2:50 | Logo, tagline, "Built with Sarvam, Pipecat, Vobiz, Wispr Flow" | "Ek baar bolo, sau jagah phone." |

Recording tips: 1440p screen capture, 125% browser zoom, dark theme, notifications off, cursor highlight on, record voice-over separately with Wispr Flow off, keep captions on screen long enough to read (DEMO_SPEED 1.0).

## 3. Finale pitch (target 5:00; trim to the slot)

| Time | Part | Content |
|---|---|---|
| 0:00 | Hook | The one-breath story (section 1), a single photo-free slide with the call log |
| 0:30 | Problem | 3 numbers with sources: families calling for days (Reuters, June 2026); 37 lakh dog bites in 2024 and hospitals short of immunoglobulin; 12.4 lakh chemists whose stock lives in their heads |
| 1:00 | Live demo | Hybrid hunt: 3 volunteer phones on stage (LIVE tiles) plus 5 labelled SIM tiles. Speak the request in Hinglish. Let the audience hear one live call on speaker |
| 3:00 | How it works | One diagram: voice in, playbook, parallel calls, read-back, verifier, early stop, voice out |
| 3:30 | Trust | Disclosure first; never green without read-back and a second check; consent-only calls; no recording |
| 4:00 | Evidence | Pilot results from M8 exactly as measured: calls made, answered, clear answers, median call length, time to hold |
| 4:30 | Vision and ask | Indian-number provider and declared caller; chemist association partnership; the same engine for donors, beds, oxygen; what we need |

## 4. Volunteer cards (stage phones)

Each volunteer holds a card, answers on speaker, and follows the script naturally. All are consenting team members or friends in the allowlist.

| Phone | Role | Script |
|---|---|---|
| vol-01 | "Sai Medicals" (Hindi) | "Hello, Sai Medicals." / "Ek minute, dekhta hoon." (wait 3 s) / "Haan ji, do vial hain." / "Chaar sau bees ka ek." / "Haan, rakh denge." / "Haan ji, bilkul sahi." |
| vol-02 | "Shree Ram" (Hindi) | "Shree Ram Pharma." / "Hold karo, check karta hoon." (stay silent; you will hear the early-stop line) |
| vol-03 | "Noor" (Telugu) | "Hello, Noor Pharmacy." / "Ledandi, ee mandu maa daggara ledu." / "Teliyadandi." |

## 5. Fallback ladder (decide in 10 seconds, say it out loud)

1. **Hybrid live** (plan A). If no phone rings within 10 s after Start: "Stage Wi-Fi is slow, let me switch to our simulated shops" and go to step 2.
2. **Demo mode** "found" scenario (works without phone lines; needs the voice service, which can run locally on the laptop).
3. **Replay** of the recorded rehearsal hunt at `/r/<share_id>`, introduced as "a replay of a real hunt we recorded on <date>".
4. **Video** (the Round 2 video) as the last resort.

Keep the kill switch one keystroke away (a terminal with the `curl` ready). If anything goes wrong on a live call: kill, apologize briefly, move to step 2.

## 6. Q&A preparation

| Question | Answer (short) |
|---|---|
| Isn't auto-calling shops spam, or illegal? | Today we only call people who agreed in person, at most 3 times a day, in shop hours, and the AI says it is an AI first. India's September 2026 TRAI amendment requires software-dialled calls to be declared to the operator; before any wider pilot we run as a declared caller through an Indian provider. |
| Will chemists talk to an AI? | That is our main risk, so we measured it: (fill in M8 numbers). Calls are short and end with a real buyer. If chemists refuse, the same engine calls people who opted in, such as blood donors. |
| What if it hears wrong? | Nothing turns green without the shop saying yes to a read-back, plus deterministic checks and a second model. Anything unclear is amber "Check". Zero false greens on our golden test set is a release gate. |
| Why not an app for chemists to update stock? | 12.4 lakh chemists will not maintain another app. They already answer the phone. Each confirmed answer also builds a stock ledger, so later searches may need fewer calls. |
| What does a search cost? | (fill from the cost meter) A hunt is a few minutes of short calls plus speech and language model usage; demo mode costs almost nothing. |
| Which languages? | Hindi, Telugu and English with code-mixing today. Sarvam covers 10 Indian languages plus English; adding one means new fixed lines and a native review. |
| Privacy? | Shops hear only a first name. No audio recording. Transcripts are deleted after 7 days. Callback numbers after 24 hours. |
| Where do shop numbers come from? | For the pilot, chemists who agreed in person. Later, partnerships with chemist associations and distributors, with opt-out honored automatically. |
| Why does the user side need voice? | Stress, low literacy, keypad phones: 200 million plus Indians still use them. Missed-call intake is next, with an Indian number. |
| Business model? | Free for families. Hospitals, insurers and NGOs pay per successful find; distributors get demand signals. |
| What did you build versus use? | We built the orchestration, parallel calls, early stop, verification, playbooks and UI. We use Sarvam models, Pipecat, Vobiz and Wispr Flow. |
| How does it scale? | Each hunt is an isolated orchestrator; scale is telephony concurrency and an Indian provider. The ledger reduces calls over time. |

## 7. Stage checklist

**Night before**
- [ ] Deployed and local voice services both work; demo "found" and "not found" run end to end.
- [ ] Rehearsal hunt recorded; replay link opens; video file on the laptop.
- [ ] Allowlist contains only the 3 stage volunteers; consent notes current; `MAX_CALLS_PER_SHOP_PER_DAY` allows rehearsals.
- [ ] Vobiz balance and concurrency checked; Sarvam credits checked.
- [ ] TTS cache warmed for the sample request, read-back and results (`/stage-rehearsal`).

**One hour before**
- [ ] Hotspot on and tested; laptop on hotspot, not venue Wi-Fi.
- [ ] Volunteer phones charged, ringer loud, Do Not Disturb off, seated near the mic.
- [ ] `APP_MODE=live`, `LIVE_DIAL_ENABLED=true`, `PUBLIC_BASE_URL` current; `/readyz` ready.
- [ ] Browser: dark theme, 125% zoom, notifications off, tabs: app, replay, kill-switch terminal.
- [ ] Screen mirroring tested at the projector resolution.

**Five minutes before**
- [ ] One dry run to vol-01 (counts toward the daily cap).
- [ ] Water, cards with volunteer scripts, timer visible.

**After**
- [ ] `LIVE_DIAL_ENABLED=false`. Thank the volunteers.
