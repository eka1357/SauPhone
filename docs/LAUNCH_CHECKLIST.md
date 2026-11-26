# LAUNCH_CHECKLIST.md

Gates before anything goes public. Part A adapts the 20-point pre-launch website list to this Next.js app. Part B is the Round 2 submission. Part C is privacy and security.

Owner: B (web) for part A, both for B and C. Tick in the PR that completes each item.

---

## A. Website pre-launch (20 items, AC-14)

Indexable pages: `/`, `/privacy`, `/terms`. App pages (`/app`, `/app/hunt/*`, `/r/*`, `/dev/*`) are `noindex` and excluded from the sitemap (they hold personal data).

| # | Item | How in this repo | Check |
|---|---|---|---|
| 1 | Server-side rendering | Landing, privacy and terms are server components, statically rendered | View source shows the hero text |
| 2 | robots.txt | `src/app/robots.ts`: allow `/`; disallow `/app`, `/r`, `/dev`; link the sitemap | `/robots.txt` |
| 3 | sitemap.xml | `src/app/sitemap.ts` with `/`, `/privacy`, `/terms` and `lastModified` | `/sitemap.xml` |
| 4 | Unique titles | Metadata API per route; template `"%s · Sau Phone"` | each page differs |
| 5 | Meta descriptions | One per indexable page, at most 155 characters | Lighthouse SEO |
| 6 | One H1 per page | Landing H1 is the tagline | axe or manual |
| 7 | Canonical tags | `alternates.canonical` built from `NEXT_PUBLIC_SITE_URL` | view source |
| 8 | Open Graph images | `src/app/opengraph-image.tsx` (1200x630, brand colors, tagline) and Twitter card metadata | share preview tools |
| 9 | Custom 404 | `src/app/not-found.tsx` ("Yeh page nahi mila", link home) | visit a bad URL |
| 10 | 301 redirects | `redirects()` in `next.config.ts` (for example `/demo` to `/app`, permanent); `www` to apex at the host | curl -I |
| 11 | Alt text | Meaningful images have alt text; decorative SVG has `aria-hidden="true"` | axe |
| 12 | Modern image formats | Any raster goes through `next/image` (WebP or AVIF); hero is inline SVG | Network tab |
| 13 | Lazy loading | Below-the-fold images lazy by default; the replay section is dynamically imported | Lighthouse |
| 14 | Organization schema | JSON-LD `Organization` and `WebSite` in the root layout (name, url, logo, sameAs: repo) | Rich Results Test |
| 15 | Breadcrumbs | `BreadcrumbList` JSON-LD and visible breadcrumbs on `/privacy` and `/terms` only | Rich Results Test |
| 16 | Internal links | Hero to `/app`; FAQ anchors; footer to privacy, terms, contact, repo | link checker |
| 17 | Analytics | Optional GA4 with `NEXT_PUBLIC_GA_MEASUREMENT_ID`; page views and coarse events only, never medicine, names or numbers | Realtime view |
| 18 | Search Console | `metadata.verification.google` from `NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION`; submit the sitemap | verified |
| 19 | Privacy policy | `/privacy`: what is collected, why, retention (from `SECURITY.md` section 2), deletion contact, AI disclosure, calls only with consent | read-through |
| 20 | Working contact | `mailto:` link to `NEXT_PUBLIC_CONTACT_EMAIL` plus the repo link (a form is P2 and would need its own rate-limited endpoint) | click it |

Also: Lighthouse mobile Performance >= 90, Accessibility 100, Best Practices >= 95, SEO 100; favicon and app icons; `theme-color` for light and dark; `lang="en"` on `<html>` with `lang` on Hindi and Telugu text.

## B. Round 2 submission (29 Nov)

- [ ] `docs/ROUND2.md` lists the official requirements; every one is met.
- [ ] Deployed URL opens on a phone over 4G; demo mode is the default; the DEMO badge is visible.
- [ ] Video within the time limit, captions readable, real-call segment labelled as a consenting volunteer.
- [ ] README: one-line pitch, screenshot or GIF, how to run demo mode, architecture summary, safety section, team, "Built with" including Wispr Flow.
- [ ] Repo visibility as required; no secrets in history (`gitleaks detect`); `.env` and `data/allowlist.csv` not tracked.
- [ ] Live dialing disabled on the deployed service unless a supervised session is running.
- [ ] License file present (MIT unless the team chooses otherwise).
- [ ] Submitted at least 6 hours before the deadline; confirmation saved.

## C. Privacy and security gate (every public release)

- [ ] `SECURITY.md` section 13 checklist done for any live session.
- [ ] Dial guard tests and the no-unguarded-dial test pass.
- [ ] Logs checked for unmasked numbers and captions (none).
- [ ] CSP and security headers present (`curl -I`).
- [ ] Hunt and replay pages `noindex`; replay shows the initial only.
- [ ] Retention job enabled; callback numbers purged after 24 hours.
- [ ] Dependency audit clean or exceptions written down.
