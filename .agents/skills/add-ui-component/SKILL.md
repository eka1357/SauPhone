---
name: add-ui-component
description: Use when adding or adapting a UI component or animation from 21st.dev, React Bits, Skiper UI, Watermelon UI, Unsection, the shadcn registry or any other copy-paste source. Keeps the design system cohesive, dependency-light and accessible.
---

# Add a UI component from an external source

Policy: `DESIGN_SYSTEM.md` section 14 and ADR-011.

## Steps
1. **Need first.** Name the component in `DESIGN_SYSTEM.md` section 10 it implements (or add a short spec there first). If a shadcn primitive already covers it, use that.
2. **Check the source.** License allows use; free tier only (no premium Skiper UI); read the code. List its runtime dependencies.
3. **Dependency gate.** Allowed runtime deps: `motion`, Radix primitives via shadcn, `lucide-react`. Reject or rewrite anything needing GSAP, three.js, OGL, WebGL, canvas libraries, or extra state libraries. Rewrite visual effects as CSS or SVG when possible (for example the React Bits Radar becomes a CSS conic-gradient `RadarField`).
4. **Install.** Registry components via `pnpm dlx shadcn@latest add <url-or-name>`; otherwise copy into `src/components/<area>/` with a kebab-case file name and a named export. Add a top comment: source URL, license, date, what was changed.
5. **Restyle to tokens.** Replace colors, radii, shadows, fonts and durations with tokens and `src/lib/motion.ts` presets. No raw hex.
6. **Accessibility.** Keyboard operable, visible focus, correct roles and aria, 44 px targets, no color-only meaning, `aria-hidden` on decorative layers.
7. **Motion.** Transform and opacity only; reduced-motion path; loops pause off-screen; respect the two-loop budget.
8. **Remove extras.** Delete network calls, analytics, demo content and unused variants.
9. **Test.** Vitest with React Testing Library for behavior; add it to `/dev/states` if it has visual states; run axe in e2e; check 360 px and 1280 px, light and dark.
10. **Measure.** Confirm the `/app` bundle stays under 180 KB gzip.
