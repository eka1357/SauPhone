# DESIGN_SYSTEM.md: Sau Phone

Design language: **"Ripples"**. One voice goes out as ripples and comes back as answers. Calm, fast, honest, Indian without cliché. Read this before writing any UI. Tokens and presets defined here are the only values UI code may use.

> **What shipped (30 Nov 2026).** The page uses a light editorial look: an off-white background with a faint dot grid, white cards, Libre Baskerville headings, Inter text, blue `#1A73E8` for Sau Phone's voice and green only for a shop that holds the medicine. Motion comes from GSAP and only moves and fades things. The principles below still hold; the exact values now live in `apps/voice/app/static/styles.css`.

---

## 1. Principles

1. **Calm under stress.** The user is anxious. One primary action per screen, short words, big targets, no clutter, no celebration.
2. **Show the work.** Every call is visible as it happens (captions, timers, status). Trust comes from transparency, like an agent "live view".
3. **Honest states.** Never green without proof. Demo, simulated and replay are always labelled. Amber "Check" is a feature, not a failure.
4. **Voice first, text always.** Every voice step has a text and a tap equivalent. Wispr Flow dictation is a first-class input.
5. **Motion explains, never decorates.** Animation shows cause and effect (your voice ripples out, a call rings, a shop answers). Ambient motion is rare, slow and stoppable.
6. **Fast on a cheap phone.** Mobile first at 360 px. Transform and opacity only. No WebGL in the app.

## 2. Brand

- **Name:** Sau Phone. Hinglish tagline: "Ek baar bolo, sau jagah phone." English: "Say it once. We call around."
- **Mark:** a small "ripple dot": a filled circle with two concentric rings; the inner dot turns green when found. Simple SVG, no third-party logos anywhere.
- **Voice and tone:** warm, brief, respectful ("ji"). Hinglish for the core voice prompts, English for detail. Never jokey about illness. Numbers as digits in UI ("₹420", "2 vials").
- **Copy rules:** sentence case; verbs on buttons ("Start calling", "Haan, call karo"); no exclamation marks; no em dashes; avoid "AI magic" language; say "AI assistant" plainly.

## 3. Color tokens

Semantic tokens switch by theme. Light is the default; dark follows `prefers-color-scheme` and a manual toggle (`data-theme="dark"`). **Dark is the stage theme** for projectors.

| Token | Light | Dark | Use |
|---|---|---|---|
| `--bg` | `#F7F5F0` | `#0A0E16` | page background (warm paper / night ink) |
| `--surface` | `#FFFFFF` | `#111827` | cards, tiles, sheets |
| `--surface-2` | `#EFEBE3` | `#182132` | chips, inputs, hover |
| `--text` | `#11141B` | `#EEF2F7` | primary text |
| `--text-muted` | `#4B5262` | `#A6B0C2` | secondary text, captions history |
| `--border` | `#D8D2C6` | `#253048` | hairlines (decorative only) |
| `--border-strong` | `#8A8475` | `#66728C` | input borders, focusable outlines (>= 3:1) |
| `--primary` | `#0B6B4B` | `#3DDC97` | primary buttons, found state ("chemist green") |
| `--primary-hover` | `#09583E` | `#2BC283` | |
| `--primary-fg` | `#FFFFFF` | `#04261A` | text on primary |
| `--accent` | `#E8A317` | `#F5B83D` | marigold highlight. **Decorative only on light** (1.99:1 on bg); never text |
| `--focus` | `#1D4ED8` | `#7AA7FF` | focus ring |
| `--danger` | `#B42318` | `#F97066` | destructive text and icons |

Verified contrast (WCAG 2.x, computed): text on bg 16.9 (light) and 17.2 (dark); muted on bg 7.2 and 8.8; primary-fg on primary 6.5 and 9.2; focus on bg 6.2 and 8.1; border-strong on surface 3.7 and 3.7.

### 3.1 Call status colors

Every status is shown with **icon + label + color**. Color is never the only signal. Tile backgrounds are a light tint; the meaning is carried by the status pill (text and icon at >= 5:1) and a 4 px left bar in the status color.

| Status | Label (en / hi-Latn) | Icon (lucide) | Light bg / fg | Dark bg / fg | Pill fg contrast L / D |
|---|---|---|---|---|---|
| `queued` | Queued / Line mein | `Clock` | `#ECE9E2` / `#4B5262` | `#1A2232` / `#A6B0C2` | 6.5 / 7.3 |
| `ringing` | Ringing / Ghanti ja rahi hai | `PhoneOutgoing` | `#E0EAFF` / `#1D47B8` | `#132447` / `#8DB4FF` | 6.6 / 7.4 |
| `talking` | Talking / Baat ho rahi hai | `AudioLines` | `#FDF0D2` / `#8A4B08` | `#33250B` / `#F5C451` | 6.0 / 9.2 |
| `confirmed` | Held for you / Rakh diya | `CircleCheck` | `#DDF5E8` / `#0B6B4B` | `#0D3325` / `#5BE3A6` | 5.7 / 8.6 |
| `available` | In stock, not held / Hai, par rakha nahi | `PackageCheck` | `#FFFFFF` + 2 px `#0B6B4B` outline / `#0B6B4B` | `#111827` + outline `#5BE3A6` / `#5BE3A6` | 6.5 / 11.0 |
| `no_stock` | Not in stock / Nahi hai | `CircleX` | `#FCE5E2` / `#B42318` | `#3A1513` / `#FF9A8F` | 5.5 / 7.9 |
| `no_answer` | No answer, Busy / Nahi uthaya | `PhoneMissed` | `#E6E8EC` / `#3B4250` | `#1E2533` / `#B9C1CF` | 8.2 / 8.5 |
| `needs_check` | Check / Check karein | `TriangleAlert` | `#FFF8E6` + 2 px dashed `#8A4B08` / `#8A4B08` | `#2E2410` + dashed `#F5C451` / `#F5C451` | 6.4 / 9.4 |
| `stopped` | Stopped / Roka gaya | `CircleMinus` | `#F1F1EF` / `#5E6472` | `#161C28` / `#8A94A8` | 5.2 / 5.6 |
| `failed` | Call failed / Call nahi laga | `OctagonAlert` | `#F1F1EF` / `#B42318` | `#161C28` / `#FF9A8F` | 5.8 / 8.3 |

`talking` and `needs_check` share amber; they differ by fill vs dashed outline, icon and label. Partial holds use `confirmed` with the label "Held 1 of 2".

## 4. Typography

| Role | Family | Notes |
|---|---|---|
| Display and headings | **Anek Latin** (variable) | distinctive width axis; use expanded width (about 112) for display if the `wdth` axis is available through `next/font`, otherwise weight only |
| UI and body (Latin) | Anek Latin | 400 to 600 |
| Devanagari | **Anek Devanagari** | same design family, so Hindi captions look native next to English |
| Telugu | **Anek Telugu** | same family |
| Numbers, timers, prices | **JetBrains Mono** | `font-variant-numeric: tabular-nums`, so timers do not jitter |

Load with `next/font/google` (self-hosted, no layout shift), `display: "swap"`, subsets `latin`, `devanagari`, `telugu`. Set `lang` on every caption element (`lang="hi"`, `lang="te"`, `lang="en"`) so screen readers switch voice and the right font applies.

Scale (rem, mobile first; desktop in brackets):

| Token | Size / line-height | Weight |
|---|---|---|
| `display` | clamp(2.25rem, 5vw + 1rem, 4.5rem) / 1.04 | 700 |
| `h1` | 2rem / 1.15 (2.5rem) | 700 |
| `h2` | 1.5rem / 1.2 (1.875rem) | 650 |
| `h3` | 1.25rem / 1.3 | 600 |
| `body-lg` | 1.125rem / 1.6 | 400 |
| `body` | 1rem / 1.6 | 400 |
| `small` | 0.875rem / 1.5 | 500 |
| `caption` | 0.9375rem / 1.5 (Latin) | 400 |
| `mono` | 0.875rem / 1.4 | 500 |

Indic scripts get `line-height: 1.75` and `font-size: 1.06em` relative to their Latin counterpart (`:lang(hi), :lang(te)`). Minimum caption size is 15 px.

## 5. Layout, spacing, breakpoints

- Spacing: 4 px base (Tailwind default scale). Common steps: 2, 3, 4, 6, 8, 12, 16 (8 px to 64 px).
- Page gutter: 16 px mobile, 24 px tablet, 32 px desktop. Max content width 1200 px; reading width 680 px.
- Breakpoints: Tailwind defaults (`sm` 640, `md` 768, `lg` 1024, `xl` 1280). Design at 360, 768, 1280.
- Hunt grid: 2 columns of compact tiles below 640 px; 2 columns of full tiles 640 to 1023; 4 columns from 1024 (8 tiles = 2 rows, ideal for a projector).
- Safe areas: respect `env(safe-area-inset-bottom)` for the bottom action bar and result sheet.
- Thumb zone: primary actions sit in the bottom third on mobile (mic, confirm, result actions).

## 6. Shape and elevation

| Token | Value | Use |
|---|---|---|
| `--radius-sm` | 8 px | chips, pills |
| `--radius` | 14 px | tiles, inputs, buttons |
| `--radius-lg` | 22 px | sheets, hero cards |
| `--radius-full` | 9999 px | mic button, status pill |
| `--shadow-1` | `0 1px 2px rgb(17 20 27 / 0.06), 0 1px 1px rgb(17 20 27 / 0.04)` | resting tile (light) |
| `--shadow-2` | `0 8px 24px rgb(17 20 27 / 0.10)` | raised tile, sheet |
| Dark elevation | no shadows; use `--surface-2` and a 1 px `--border`, plus a soft inner glow on the found tile | |

## 7. Iconography

lucide-react, 20 px in tiles, 24 px in buttons, 1.75 stroke. Icons always paired with text except the mic (which has an `aria-label`). No brand logos (Sarvam, Vobiz, Wispr Flow appear as text in "Built with").

## 8. Signature visuals (chosen from the 20 animation styles)

| Style | Decision | Where and how |
|---|---|---|
| **Water ripples** | **Chosen, core metaphor** | Mic listening rings driven by input level; the "dispatch" moment when calls go out; landing hero. SVG circles animated with transform and opacity |
| **Aurora gradient** | **Chosen, ambient, landing only** | Dark hero background: two blurred radial gradients drifting slowly (30 s loop, transform only). Off on reduced motion |
| **Radar sweep** (not in the list; idea from React Bits "Radar") | **Chosen, functional** | Behind the hunt grid while dialing: a conic-gradient wedge rotating every 4 s at 6% opacity. Stops when the hunt ends. Pure CSS, no WebGL |
| Slime mold | Pitch video only | Great "network finding food" metaphor, too heavy for the app. Make it in Jitter for the video if time allows |
| Boids, Voronoi, isometric city | Rejected for v1 | Interesting (many agents, catchment areas, city of shops) but costly and off-message in 30 seconds |
| Fireworks | Rejected | Celebration is wrong for medical urgency |
| Matrix rain, starfield warp, infinite tunnel | Rejected | Sci-fi and hacker clichés; erode trust |
| Chrome metal, low poly 3D, wireframe terrain | Rejected | Need 3D libraries; cold and unrelated |
| Ink in water, smoke, reaction diffusion | Rejected | Heavy and slow to read |
| Stained glass, origami, kaleidoscope, spirograph | Rejected | Decorative, no meaning here |

## 9. Motion system

Library: `motion` (`import { motion, AnimatePresence, MotionConfig, useReducedMotion } from "motion/react"`). Wrap the app in `<MotionConfig reducedMotion="user">`.

### 9.1 Tokens (`apps/web/src/lib/motion.ts`)

```ts
export const dur = { instant: 0.08, fast: 0.15, base: 0.24, slow: 0.4, deliberate: 0.6 } as const;
export const ease = {
  out: [0.22, 1, 0.36, 1],      // entering, settling
  inOut: [0.65, 0, 0.35, 1],    // moving between states
  in: [0.55, 0, 1, 0.45],       // leaving
} as const;
export const spring = {
  snappy: { type: "spring", stiffness: 520, damping: 34, mass: 0.9 }, // buttons, chips
  gentle: { type: "spring", stiffness: 240, damping: 28 },            // tiles, layout
  sheet: { type: "spring", stiffness: 380, damping: 36 },             // bottom sheet
} as const;
export const stagger = { chips: 0.04, tiles: 0.06 } as const;
```

CSS mirrors for non-Motion transitions: `--dur-fast: 150ms; --dur-base: 240ms; --dur-slow: 400ms; --ease-out: cubic-bezier(0.22, 1, 0.36, 1); --ease-in-out: cubic-bezier(0.65, 0, 0.35, 1);`

### 9.2 Rules

1. Animate only `transform`, `opacity`, and sparingly `filter`. Never animate layout properties directly; use Motion `layout`.
2. Status changes finish within 400 ms. Nothing blocks input while animating.
3. At most two ambient (looping) animations on screen: radar sweep and the active "talking" waveform. Loops pause when off-screen (`useInView`) and when the tab is hidden.
4. Reduced motion: no loops, no ripples, no radar; state changes become 150 ms opacity and color fades; countdown rings become text ("0:23").
5. Haptics: `navigator.vibrate(30)` on found and on hold-to-confirm completion, only on supported Android browsers, never on iOS (no API), behind a try/catch.

### 9.3 Choreography of key moments

| Moment | Motion | Duration |
|---|---|---|
| Mic idle | ring breathes, scale 1 to 1.04 | 2.4 s loop (off on reduced motion) |
| Listening | 3 rings scale with input RMS (reactive, not looping); label "Sun rahe hain..." | live |
| Transcribing | rings collapse into a progress arc around the mic | until response |
| Chips appear | each chip y 8 to 0, opacity 0 to 1, `spring.snappy`, stagger 40 ms | about 400 ms |
| Chip edited | Motion `layout` resize; invalid value shakes x [-4, 4, -2, 2, 0] | 240 ms |
| Dispatch (confirm) | confirm button shrinks to a dot, 8 ripples expand, tiles enter from center to grid (`layout`, stagger 60 ms) | <= 700 ms |
| Ringing | phone icon wiggles +-8 deg 3 times every 2 s; pill has a soft blue pulse ring | loop while ringing |
| Talking | 5-bar waveform in the pill animates while a caption arrived in the last 2 s | live |
| Caption arrives | new line y 6 to 0 and fade in; previous line fades to `--text-muted` | 150 ms |
| Line wait | countdown ring around the pill icon, 60 s, label "Line par 0:23" | 60 s |
| Confirmed | 4 px bar and border draw in green, check icon path draws (pathLength 0 to 1), tile tint flashes 0 to 15% to 8%, haptic | 400 ms |
| Early stop | other tiles desaturate (`saturate(0.4)`) and fade to 70%; their pills cross-fade to "Stopped" | 240 ms |
| Result sheet | slides up with `spring.sheet`; green ripple dot scales in; actions stagger 40 ms | about 450 ms |
| Not found | summary card fades up; "Agli 8 dukaanon ko call karoon?" button appears last | 300 ms |

## 10. Components

Shared rules: all interactive targets >= 44 x 44 px (WCAG minimum is 24 px; we choose 44). Visible focus ring: 2 px `--focus`, 2 px offset. Every component works by keyboard and has a reduced-motion path.

### MicButton (`components/intake/mic-button.tsx`)
- **Anatomy:** 88 px circle (96 px on desktop), mic icon, ripple layer, label below ("Bolo, kaunsi dawai chahiye?").
- **States:** `idle`, `requesting-permission`, `listening`, `transcribing`, `error` (permission denied, too long, no speech).
- **Behavior:** tap to start, tap to stop; Space or Enter toggles; auto-stop after 2.5 s of silence following speech or at 30 s. Shows a small timer while listening.
- **A11y:** `aria-pressed` reflects listening; `aria-label` changes ("Start speaking" / "Stop and send"); status text in a polite live region.
- **Before the browser permission prompt:** show a one-line primer ("We need the mic only while you hold this screen open"), pattern from mobile permission flows.

### FlowTextInput
- Large textarea (min 3 rows, auto-grow to 6), placeholder "Ya yahan likhiye. Wispr Flow se bolkar bhi likh sakte hain.", Enter submits, Shift+Enter newline, character limit 300. Plain `textarea` with `autocomplete="off"`, `spellcheck="false"`, so dictation tools type into it normally.

### RequestChips
- One chip per field: medicine, strength, form, quantity, area, needed by, name. Tap to edit inline (input or select). Low-confidence fields (< 0.6) get a dashed border and "?" badge. Required missing field shows as an empty chip with a prompt.

### ClarifyChoice
- Question text plus 2 to 4 large option buttons ("Cisplatin" / "Carboplatin"). Arrow keys move between options.

### ReadbackBar
- Plays the read-back audio; shows the sentence; buttons **Haan, call karo** (primary) and **Badlo** (secondary). Replay icon button.

### HoldToConfirm (live mode only)
- Button with a progress ring that fills over 1.2 s while held (pointer or Space). Release early: ring springs back. Complete: haptic, then start.
- **Accessible alternative:** pressing Enter or activating via a screen reader opens a confirm dialog "Start real calls to 3 phones?" with Confirm and Cancel. Hold is never the only way.

### ModeBadge
- `DEMO` (neutral pill, "Simulated shops"), `LIVE` (red dot + "Real calls"), `SIM` on individual tiles in hybrid hunts, `REPLAY` on share pages. Always visible in the header.

### HuntHeader
- Medicine summary ("Cisplatin 50 mg x 2"), elapsed timer (mono), counters ("4 talking, 1 found"), Cancel button. Sticky on mobile.

### CallTile
- **Anatomy:** left 4 px status bar; shop name (h3) and area; language badge ("हिं", "తె", "EN"); status pill; timer; last two captions (agent and shop icons); footer facts when known ("2 vials, ₹420").
- **Compact variant (< 640 px):** name, pill, last caption (2 lines, truncated). Tap opens a sheet with the full transcript and facts.
- **A11y:** the tile is an `article` with `aria-labelledby` (shop name) and `aria-describedby` (status). Captions region is not live (too chatty); status changes are announced by LiveAnnouncer.

### StatusPill
- Icon + label + optional timer. Colors from section 3.1. Never shows color alone.

### CaptionLine
- Speaker icon (agent: small ripple dot; shop: store icon), text in native script with `lang`, optional English gloss below in `--text-muted` (toggle "Show English" in the header, default on for live demos).

### RadarField
- Decorative (`aria-hidden="true"`), absolutely positioned behind the grid, conic-gradient wedge rotating every 4 s at 6% opacity while `dialing`. Hidden on reduced motion and on devices with `navigator.hardwareConcurrency <= 4`.

### ResultSheet
- Bottom sheet on mobile, right panel on desktop. Content: big title "Mil gaya" with green ripple dot; shop, address, quantity, price per unit, held until (IST), language; actions: **Directions** (maps link), **Call shop** (live shops only, `tel:`), **Share** (Web Share API, copy fallback). Secondary: backup holds, "available" shops, referrals, needs-check list with "Call them yourself". Spoken result plays once automatically after the user's confirm gesture; replay button.

### LiveAnnouncer
- One polite live region for the whole app. Throttled to at most one message every 2 s; merges updates ("Sai Medicals: held for you. 2 calls still active."). Assertive only for errors.

### StatusLegend
- Collapsible legend listing all statuses with icon and label, for judges and first-time users.

## 11. Screens

### 11.1 Landing `/`
1. **Hero (dark section):** H1 "Ek baar bolo. Sau jagah phone." Sub: "Tell Sau Phone the medicine you need. It calls nearby chemists at the same time, in their language, and tells you who has it on hold for you." CTAs: **Try the demo** (primary, to `/app`), **Watch a real call** (to the rehearsal replay). Visual: ripple field from a mic to 8 pins, one pin turns green, 10 s loop, paused off-screen.
2. **How it works:** 3 steps with small motion on scroll-in (Bolo, 8 calls at once, Mil gaya).
3. **See it live:** a muted looping mini replay with bilingual captions.
4. **Safety:** four cards: "Says it is an AI in the first sentence", "Only your first name is shared", "Never gives medical advice", "Never marked found without a read-back and a second check".
5. **Why it matters:** 3 numbers with sources (37 lakh dog bites in 2024; 12.4 lakh chemists; families calling for days).
6. **Built with:** text list (Sarvam, Pipecat, Vobiz, Wispr Flow, Next.js).
7. **FAQ:** Is this a real call? Which languages? What do chemists hear? What data is stored? What about TRAI rules?
8. **Footer:** privacy, terms, contact, source code.

### 11.2 Intake `/app`
- Mobile: header (logo, ModeBadge, theme, language), center MicButton, FlowTextInput below, demo scenario picker (Demo mode only: "Found" / "Not found"). After parse: chips + ReadbackBar slide in; mic shrinks to the top.
- Desktop: two columns: input left, live chips right.
- Error states: mic denied (text box focused with hint), unclear audio (FR-IN-6 copy), restricted medicine (calm explanation, link to hospital pharmacy advice), live unavailable (offer demo).

### 11.3 Hunt `/app/hunt/[huntId]`
- Header (HuntHeader + ModeBadge), RadarField behind an 8-tile grid, LiveAnnouncer, optional desktop "Timeline" side panel (time-stamped log of events, like an agent live view).
- On `found`: ResultSheet opens, other tiles dim. On `exhausted`: summary card with next steps. On `failed`: error card with "Run the demo instead".

### 11.4 Replay `/r/[shareId]`
- Same hunt view, `REPLAY` badge, "Recorded on 26 Nov 2026, 14:05 IST", play/pause, 1x/2x. `noindex`.

### 11.5 Privacy, terms, 404
- Plain reading layout, 680 px width. 404: "Yeh page nahi mila" with a link home.

## 12. Microcopy (`apps/web/src/content/en.ts`; `hi.ts`, `te.ts` in P1)

| Key | en (P0, Hinglish where it is a voice prompt) | hi | te |
|---|---|---|---|
| `home.prompt` | Bolo, kaunsi dawai chahiye? | बोलिए, कौन सी दवा चाहिए? | ఏ మందు కావాలో చెప్పండి |
| `home.hint` | Say the medicine, strength, how many, and where. | दवा का नाम, mg, कितनी और कहाँ चाहिए, बोलिए। | మందు, మోతాదు, ఎన్ని, ఎక్కడ చెప్పండి. |
| `home.textPlaceholder` | Ya yahan likhiye. Wispr Flow se bolkar bhi likh sakte hain. | या यहाँ लिखिए। Wispr Flow से बोलकर भी लिख सकते हैं। | లేదా ఇక్కడ రాయండి. Wispr Flow తో మాట్లాడి కూడా రాయొచ్చు. |
| `confirm.title` | Sahi hai? | सही है? | సరేనా? |
| `confirm.cta` | Haan, call karo | हाँ, कॉल करो | అవును, కాల్ చేయండి |
| `confirm.edit` | Badlo | बदलो | మార్చండి |
| `hunt.calling` | Aas-paas ki 8 dukaanon ko phone kiya ja raha hai | आस-पास की 8 दुकानों को फ़ोन किया जा रहा है | దగ్గరలోని 8 షాపులకు ఫోన్ చేస్తున్నాం |
| `result.found` | Mil gaya | मिल गया | దొరికింది |
| `result.notFound` | 8 dukaanon mein nahi mila | 8 दुकानों में नहीं मिला | 8 షాపుల్లో దొరకలేదు |
| `result.nextBatch` | Agli 8 dukaanon ko call karoon? | अगली 8 दुकानों को कॉल करूँ? | ఇంకో 8 షాపులకు కాల్ చేయాలా? |
| `error.unclear` | Awaaz saaf nahi aayi. Phone munh ke paas laakar dobara boliye. | आवाज़ साफ़ नहीं आई। फ़ोन मुँह के पास लाकर दोबारा बोलिए। | వాయిస్ స్పష్టంగా రాలేదు. ఫోన్ దగ్గర పెట్టుకుని మళ్ళీ చెప్పండి. |
| `mode.demo` | Demo: simulated shops | डेमो: नकली दुकानें | డెమో: సిమ్యులేటెడ్ షాపులు |
| `mode.live` | Live: real calls | लाइव: असली कॉल | లైవ్: నిజమైన కాల్స్ |

Hindi and Telugu strings need a native-speaker review before P1 release (owner: team).

## 13. Accessibility checklist (WCAG 2.2 AA)

- [ ] Text contrast >= 4.5:1, large text >= 3:1, UI component and focus indicators >= 3:1 (tokens above pass).
- [ ] Status never conveyed by color alone (icon + label).
- [ ] Target size >= 24 x 24 px everywhere (2.5.8); we use 44 px.
- [ ] Focus visible and not obscured by sticky header or sheets (2.4.7, 2.4.11).
- [ ] Full keyboard path: mic toggle, text submit, chip edit, confirm, cancel, result actions, sheet close (Esc).
- [ ] Hold-to-confirm has a dialog alternative.
- [ ] Live access code field allows paste and password managers (3.3.8).
- [ ] `lang` attribute on every caption and on non-English UI text (3.1.2).
- [ ] One polite live region, throttled; errors assertive.
- [ ] Reduced motion honored (no loops, no ripples).
- [ ] Zoom to 200% and 320 px width without loss of content or horizontal scroll (1.4.4, 1.4.10).
- [ ] Forms have visible labels; errors say how to fix.
- [ ] Media: spoken result is also shown as text.
- [ ] No timeouts on the user side; hunts end on their own but the result stays.
- [ ] axe-core: zero serious or critical violations (AC-10).

## 14. What we take from each resource (and what we skip)

| Resource | Take | Skip |
|---|---|---|
| motion.dev | All app motion: `layout`, `AnimatePresence`, `MotionConfig`, `useReducedMotion`, `useInView`, `animate` for counters | |
| React Bits | Ideas: Radar (as CSS RadarField), Hold Button (pattern for HoldToConfirm), BorderGlow (found tile glow), Soft Aurora (hero gradient, as CSS) | Any component needing OGL, three.js or GSAP |
| 21st.dev | Voice input patterns: live waveform level meter and recorder states (ElevenLabs UI waveform components as reference) for MicButton | Components that add dependencies |
| Skiper UI | Free components only, if dependency-free (for example animated number for landing stats) | Premium components |
| Watermelon UI | Dashboard and table blocks for the admin metrics page and the end-of-hunt summary; its CSS-variable theming maps to our tokens | |
| Unsection | Landing section skeletons (hero, steps, features, FAQ, CTA, footer) | Their styling |
| Manus | Agent "live view": visible per-step progress, a timeline log, shareable replay links | |
| Bklit UI | Ring or gauge idea for "found in 25 s"; hand-draw the SVG if it needs a chart library | |
| ScreensDesign | Mobile permission-priming and bottom-sheet result patterns from top apps | |
| Realtime Colors | Preview our tokens on a generic layout in light and dark | Its generated palette (ours is fixed) |
| Toolfolio | Finding utilities (OG image, favicon, contrast checkers) | Code dependencies |
| Lenis | Smooth scroll on `/` only, P1, off for reduced motion | App routes |
| GSAP | | Not used (ADR-011) |
| Barba.js | | Not used (Next.js routing) |
| Jitter | Demo video titles, ripple intro, social and OG animations | In-app use |

Rule for any copied component: no new runtime dependency besides `motion`; restyle to tokens; add reduced-motion and keyboard behavior; pass axe; note the source in a comment. Use `/add-ui-component`.

## 15. Implementation notes

### 15.1 Tailwind v4 tokens (`apps/web/src/styles/globals.css`)

```css
@import "tailwindcss";

@custom-variant dark (&:where([data-theme="dark"], [data-theme="dark"] *));

:root {
  --bg: #F7F5F0; --surface: #FFFFFF; --surface-2: #EFEBE3;
  --text: #11141B; --text-muted: #4B5262;
  --border: #D8D2C6; --border-strong: #8A8475;
  --primary: #0B6B4B; --primary-hover: #09583E; --primary-fg: #FFFFFF;
  --accent: #E8A317; --focus: #1D4ED8; --danger: #B42318;
  --radius-sm: 8px; --radius: 14px; --radius-lg: 22px;
  --dur-fast: 150ms; --dur-base: 240ms; --dur-slow: 400ms;
  --ease-out: cubic-bezier(0.22, 1, 0.36, 1); --ease-in-out: cubic-bezier(0.65, 0, 0.35, 1);
  color-scheme: light;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) { /* same values as [data-theme="dark"] */ }
}
[data-theme="dark"] {
  --bg: #0A0E16; --surface: #111827; --surface-2: #182132;
  --text: #EEF2F7; --text-muted: #A6B0C2;
  --border: #253048; --border-strong: #66728C;
  --primary: #3DDC97; --primary-hover: #2BC283; --primary-fg: #04261A;
  --accent: #F5B83D; --focus: #7AA7FF; --danger: #F97066;
  color-scheme: dark;
}

@theme inline {
  --color-bg: var(--bg);
  --color-surface: var(--surface);
  --color-surface-2: var(--surface-2);
  --color-text: var(--text);
  --color-text-muted: var(--text-muted);
  --color-border: var(--border);
  --color-border-strong: var(--border-strong);
  --color-primary: var(--primary);
  --color-primary-hover: var(--primary-hover);
  --color-primary-fg: var(--primary-fg);
  --color-accent: var(--accent);
  --color-focus: var(--focus);
  --color-danger: var(--danger);
  --font-display: var(--font-anek-latin);
  --font-sans: var(--font-anek-latin), var(--font-anek-devanagari), var(--font-anek-telugu), system-ui, sans-serif;
  --font-mono: var(--font-jetbrains-mono), ui-monospace, monospace;
}

body { background: var(--bg); color: var(--text); }
:lang(hi), :lang(te) { line-height: 1.75; font-size: 1.06em; }
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { animation-duration: 0.01ms !important; animation-iteration-count: 1 !important; transition-duration: 0.01ms !important; }
}
```

Duplicate the dark values inside the `prefers-color-scheme` block (CSS cannot reference another selector's variables). Status colors live in `apps/web/src/lib/status.ts` as a typed map from `CallStatus` to `{ label, icon, lightBg, lightFg, darkBg, darkFg, variant }`, using the values in section 3.1.

### 15.2 Fonts (`app/layout.tsx`)

`Anek_Latin`, `Anek_Devanagari`, `Anek_Telugu`, `JetBrains_Mono` from `next/font/google`, each with a CSS `variable` (`--font-anek-latin` etc.), `display: "swap"`. Preload only Anek Latin.

### 15.3 Performance budget

`/app` route JS <= 180 KB gzip. No images above the fold except inline SVG. Lazy-load the landing replay section. Avoid layout thrash in tiles: fixed tile heights per breakpoint, captions clamp to 2 lines.
