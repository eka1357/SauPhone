# SETUP_ACCOUNTS.md

Everything a human must set up: tools, accounts, keys, and where each `.env` value comes from. Coding agents cannot do these steps for you. Do the "today" items on 26 Nov.

---

## 1. Local tools (both teammates)

| Tool | Version | Windows (PowerShell) | macOS |
|---|---|---|---|
| Git | latest | `winget install Git.Git` | `xcode-select --install` |
| Node.js | LTS, 24 or newer | `winget install OpenJS.NodeJS.LTS` | `brew install node` |
| pnpm | via Corepack | `corepack enable` then `corepack prepare pnpm@latest --activate` | same |
| uv | latest | `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 \| iex"` | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| Python | 3.12 (managed by uv) | `uv python install 3.12` | same |
| Tunnel | ngrok or cloudflared | `winget install ngrok.ngrok` or `winget install Cloudflare.cloudflared` | `brew install ngrok` or `brew install cloudflared` |
| Wispr Flow | latest | for dictating prompts and for the demo text box | |

Check: `node -v`, `pnpm -v`, `uv --version`, `uv run python --version`.

## 2. Accounts and keys

### 2.1 Sarvam AI (today, required for anything voice)

1. Sign in at the Sarvam dashboard and open key management: https://indus.sarvam.ai/key-management
2. Create a key, copy it to `SARVAM_API_KEY`. Check your credit balance.
3. Listen to Bulbul v4 Flash voices in the Voices guide (https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/voices). Pick one conversational persona; set `SARVAM_TTS_VOICE` (and optional `SARVAM_TTS_VOICE_HI`, `SARVAM_TTS_VOICE_TE`). Confirm on a real phone call in M1, because 8 kHz phone audio changes how voices sound.

### 2.2 Twilio (today, required for live calls)

1. Sign up at https://console.twilio.com. Copy **Account SID** and **Auth Token** to `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`.
2. **Upgrade the account** (add a small balance, for example USD 20). Trial accounts can only call up to 5 verified numbers, play a trial message before your TwiML, allow at most 5 concurrent calls and cut calls at 10 minutes.
3. Buy one voice-capable number (a low-cost international number is fine). Twilio's India guidelines say calls to India can only be made from international, non-Indian numbers. Put it in `TWILIO_FROM_NUMBER` (E.164, for example `+1...`).
4. In Voice settings, open **Geo permissions** and enable **India** (and your own test country only if needed). Leave everything else off.
5. Create a **usage trigger** (billing alert) at a low amount, for example USD 10.
6. Tell volunteers the caller ID will look foreign.
7. Note: the default outbound rate is about 1 call per second; we pace with `DIAL_INTERVAL_MS=1100`.

### 2.3 Tunnel for local live tests

```bash
ngrok http 8000
# or
cloudflared tunnel --url http://localhost:8000
```

Copy the `https://...` URL into `PUBLIC_BASE_URL` and restart the voice service. Free URLs change on every restart; update `.env` each time.

### 2.4 Database (deploy day; local uses SQLite)

1. Create a Supabase project in the **Mumbai (South Asia)** region.
2. Open **Connect**, copy the **Session pooler** connection string, change the scheme to `postgresql+asyncpg://`, and put it in `DATABASE_URL`.
3. If you use the transaction pooler (port 6543), the code must pass `connect_args={"statement_cache_size": 0}` for asyncpg.
4. Run `pnpm db:migrate` against it once.

### 2.5 Gemini verifier (optional)

1. Create an API key in Google AI Studio (https://aistudio.google.com/apikey) and set `GEMINI_API_KEY`.
2. Set `GEMINI_MODEL` to the current Flash model id shown in AI Studio, and `VERIFIER_PROVIDER=gemini`.

### 2.6 Web hosting (deploy day)

1. Vercel: import the GitHub repo; **Root Directory** `apps/web`; framework Next.js; install with pnpm.
2. Environment: `NEXT_PUBLIC_VOICE_API_URL` (the deployed voice URL), `NEXT_PUBLIC_SITE_URL` (the Vercel URL or custom domain), optional `NEXT_PUBLIC_CONTACT_EMAIL`, analytics ids.

### 2.7 Voice service hosting (deploy day)

1. Use a host that supports long-lived WebSockets with a region in Singapore or Mumbai (for example Railway, Render or Fly.io). Not serverless.
2. Deploy from `apps/voice/Dockerfile`, exactly **one** instance, health check path `/healthz`.
3. Set all non-`NEXT_PUBLIC_` variables from `.env.example`, with `PUBLIC_BASE_URL` = the service's HTTPS URL, `WEB_ORIGIN` = the Vercel URL, `TRUST_PROXY_HEADERS=true`, `LOG_FORMAT=json`.
4. Upload the allowlist as a secret file or mount it; never commit it.

### 2.8 Google Search Console and analytics (finale, optional)

Add the site in Search Console, take the HTML-tag verification token into `NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION`, submit `/sitemap.xml`. Analytics id into `NEXT_PUBLIC_GA_MEASUREMENT_ID`.

## 3. Generate local secrets

```bash
uv run python -c "import secrets; print(secrets.token_urlsafe(32))"   # APP_SECRET
uv run python -c "import secrets; print(secrets.token_urlsafe(32))"   # ADMIN_TOKEN
uv run python -c "import secrets; print(secrets.token_urlsafe(9))"    # LIVE_ACCESS_CODE
```

## 4. Allowlist (consenting volunteers only)

1. Copy `data/allowlist.example.csv` to `data/allowlist.csv` (gitignored).
2. One row per consenting phone: real E.164 number, languages separated by `|`, `consent_by`, `consent_at` (ISO time with `+05:30`), `consent_note` with scope and end date. Follow `SECURITY.md` section 5.
3. The loader rejects rows without consent or with invalid numbers; check `/readyz`.

## 5. Where every `.env` value comes from

| Variable | Needed for | Source |
|---|---|---|
| `SARVAM_API_KEY` | intake, live calls, verifier (sarvam) | section 2.1 |
| `SARVAM_TTS_VOICE*` | phone and browser voice | Sarvam Voices guide, chosen by ear |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER` | live calls | section 2.2 |
| `PUBLIC_BASE_URL` | live calls | tunnel (2.3) or voice host (2.7) |
| `APP_SECRET`, `ADMIN_TOKEN`, `LIVE_ACCESS_CODE` | always (live needs all) | section 3 |
| `DATABASE_URL` | deployed | section 2.4 (empty locally) |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | optional verifier | section 2.5 |
| `WEB_ORIGIN`, `NEXT_PUBLIC_*` | always | local defaults or Vercel URL |
| everything else | limits and flags | keep defaults from `.env.example` |

## 6. Setup check

- [ ] `pnpm dev` runs; http://localhost:3000 loads; http://localhost:8000/readyz is `ready`.
- [ ] Demo hunt "found" completes in the browser.
- [ ] `uv run --project apps/voice python -m app.tools.dial_test --shop vol-01` (M1) rings a volunteer phone after you type the confirmation.
- [ ] Twilio usage alert configured; geo permissions India only.
- [ ] No secrets in git: `git status` shows `.env` and `data/allowlist.csv` untracked.
