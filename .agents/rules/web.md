---
trigger: glob
globs: "apps/web/**"
description: Rules for the Next.js web app (UI, design tokens, motion, accessibility, data flow, privacy)
---

# Web app rules (apps/web)

Read `DESIGN_SYSTEM.md` before any UI change and `docs/API_CONTRACT.md` before touching data flow.

## Structure and data
- Next.js 16 App Router, TypeScript strict. Server components by default; add `"use client"` only to interactive leaves (mic, chips, hunt view, sheets).
- All calls to the voice service go through `src/lib/api.ts`. Validate every response and every SSE event with the zod schemas in `src/lib/contracts.ts`.
- Hunt state comes only from `src/lib/hunt-reducer.ts` (pure, ignores `seq` <= last applied) fed by `src/lib/use-hunt-stream.ts`. The UI never decides business outcomes (confirmed, early stop); it renders what the events say.
- Keep the hunt `view_token` in memory plus `sessionStorage` keyed by hunt id, wrapped in try/catch. Never send it to analytics.

## Design tokens and styling
- Use token classes only (`bg-bg`, `bg-surface`, `bg-surface-2`, `text-text`, `text-text-muted`, `border-border`, `border-border-strong`, `bg-primary`, `text-primary-fg`, `ring-focus`, `text-danger`). No raw hex values, no ad-hoc colors.
- Status visuals come only from `src/lib/status.ts` (icon + label + colors per `CallStatus`). Never show status by color alone.
- Radius, spacing and type follow `DESIGN_SYSTEM.md` sections 4 to 6. Fixed tile heights per breakpoint to avoid layout shift.

## Motion
- Only `motion/react`. Use presets from `src/lib/motion.ts` (`dur`, `ease`, `spring`, `stagger`). Animate transform and opacity; use `layout` for size and position changes.
- At most two looping animations on screen; pause loops off-screen (`useInView`) and when the tab is hidden.
- Every animated component has a reduced-motion path (`useReducedMotion`); the app root has `<MotionConfig reducedMotion="user">`.
- No GSAP, Barba.js, three.js or WebGL in the app. Lenis only on `/`.

## Accessibility (WCAG 2.2 AA)
- Interactive targets at least 44 x 44 px; visible 2 px focus ring; full keyboard path; Esc closes sheets and dialogs.
- Use shadcn/Radix primitives for dialogs, sheets and tooltips (focus trap, aria).
- Set `lang` on every caption and on Hindi or Telugu UI text. Announce status changes only through `LiveAnnouncer` (polite, throttled).
- Hold-to-confirm always has a dialog alternative. Mic always has the text box alternative.

## Copy
- All user-facing strings live in `src/content/{en,hi,te}.ts`; no literals in components. Voice prompts in Hinglish, details in English. No em dashes, no exclamation marks.
- Demo, simulated and replay content is always labelled (`ModeBadge`, SIM tile badge, REPLAY banner).

## Performance and privacy
- `/app` route JS <= 180 KB gzip. Dynamic-import heavy, below-the-fold parts. Fonts via `next/font` only.
- Never put medicine names, captions, names or phone numbers in analytics, logs or URLs (except the hunt token in the SSE query string, required by EventSource).

## Before you say done
- `pnpm check` and the relevant Playwright specs pass.
- Looked at the screen at 360 px and 1280 px, light and dark, with reduced motion on.
- New components from external sites went through `/add-ui-component`.
