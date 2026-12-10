# Launching Lumina on one small server

## Essentials at a glance

**Where it runs** — one Hetzner server (beta: CPX22 in Helsinki) for API + both workers +
Postgres + media on its disk; Cloudflare Pages (free) for the Studio and the landing page;
Cloudflare DNS; Caddy for TLS. **Fixed cost ≈ €8–14/month.** Everything else is provider usage, which credits
must cover.

**Must be true before the first stranger signs up**

| # | Item | Why it blocks |
|---|---|---|
| 1 | ~~Replace `ANTHROPIC_API_KEY`~~ **done** (authenticates) | — |
| 2 | ~~`/assets/{id}` open to anyone~~ **done** — media now needs a session (bearer or the `/assets`-scoped cookie) | a leaked link no longer plays for strangers; per-owner checks are a later schema change |
| 3 | ~~Tariffs enforced~~ **done** — draft 4 · scene 15 · export 2 · voice 10/min, held before the work and booked at the held amount; watermark stays on until an account has bought credits | the 500 welcome credits are now a real cap on what a beta account can spend |
| 4 | ~~Rate limit on `/auth/signup` and `/auth/session`~~ **done** (#52) — in the API itself (`api/limits.py`): sign-ups and sign-ins per address, wrong passwords per account; `api.` is DNS-only, so Cloudflare's rules never see it | — |
| 5 | ~~Production settings~~ **done** — checked on the live server, 22 Nov 2026 (#26): production mode (so the API refuses a development or short `LUMINA_SECRET_KEY` at start); `WEB_BASE_URL` is `https://app.lumina-video.app` (sign-in returns only there, `localhost` and other sites refused); CORS allows the app and the landing page only; Google and GitHub redirect URIs on `https://api.lumina-video.app/auth/oauth/<provider>/callback`; every app link on the landing page goes to the app (its script swaps the `localhost` tag for `app.` on its own domain) | — |

**Decided (23 Nov 2026, #34): KBZPay only, confirmed by hand.** Profile → Plan & credits shows
the packs (1,000 credits 45,000 Ks · 3,000 130,000 Ks · 10,000 420,000 Ks), the QR
(`apps/web/public/pay/kbzpay-qr.jpg`) and the phone number. The creator pays, then sends the
receipt's screenshot; the bot posts it to the team's Telegram group with
Confirm and Reject buttons, and a confirm adds the credits (`api/routers/payments.py`). On the
server it needs, in `.env.production`: `KBZPAY_PHONE`, `KBZPAY_NAME` (quoted),
`TELEGRAM_PAYMENTS_CHAT_ID` (the group, a negative number) and `TELEGRAM_WEBHOOK_SECRET` (any
long random string); then, once, `docker compose … exec api python -m lumina.platform.team
webhook`, which tells Telegram to send the button presses to `/payments/telegram`. Without
`KBZPAY_PHONE` buying shows as coming soon.

**USDT or USDC for buyers outside Myanmar (29 Nov 2026).** The same check by hand: the buyer
sends to our wallet, then a screenshot and, if they have it, the transaction ID; one transaction
can only pay once. The wallets are `CRYPTO_WALLETS` in `.env.production`, one line of JSON in
single quotes, e.g. `CRYPTO_WALLETS='[{"coin":"USDT","network":"BNB Chain (BEP-20)","address":"0x…"},
{"coin":"USDC","network":"BNB Chain (BEP-20)","address":"0x…"}]'` (on one line). Only USDT and
USDC are accepted. `restart` does not read the file again: recreate the API with `up -d api`.
Without wallets the option shows as coming soon.

**Sign in with Telegram (24 Nov 2026).** A public bot, separate from the team's: "Continue with
Telegram" opens it with a code, it asks "Sign in to Lumina Video?", and Yes signs the browser in
(`api/routers/telegram.py`). Profile → Connected accounts → Telegram joins it to an existing
account; pressing Start there also lets the bot write to that person later (announcements).
Accounts made with Telegram have no email until Google or GitHub is joined. On the server it
needs, in `.env.production`: `TELEGRAM_LOGIN_BOT_TOKEN`, `TELEGRAM_LOGIN_BOT_NAME` (its username,
no @) and `TELEGRAM_LOGIN_WEBHOOK_SECRET` (any long random string); then, once,
`docker compose … exec api python -m lumina.platform.bot webhook`. Without them the button stays
hidden and the Connected accounts row says Soon.

**Known gap (18 Oct):** the Generate-video lane's narration goes through the provider router,
and no real text-to-speech provider is registered there — the router reports "every provider
failed for text_to_speech" with nothing tried, the job fails, and its credits are refunded.
Narrate and Dub use Gemini directly (`execution/speak.py`) and are unaffected. Until a TTS
provider is added to the router, Generate-video drafts come back silent. Not a beta blocker
— the other four lanes are the beta — but it is the first product gap to close after it.

**Nice before launch, not blocking** — Sentry DSN, uptime check on `/health`, nightly
`pg_dump` to R2, eslint actually installed, native review of the JA/KO/ZH/TH landing copy.

---


What this is: the cheapest arrangement that runs the whole product for real users, with the
reasons behind each choice, and the order to do things in. Nothing here needs AWS.

## The shape

Four processes, one database, one object store, two static sites.

| Process | Needs | Where |
|---|---|---|
| API (`uvicorn lumina.api.main:app`) | Python, Postgres | the server |
| `light` worker (planning, LLM, provider polling) | Python, Postgres | the server |
| `cpu-render` worker (ffmpeg + Chromium) | Python, ffmpeg, Chromium, **CPU** | the server |
| Postgres 16 | disk | the server |
| media (uploads, renders) | disk, streamed through the API behind the session | the server (R2 later — see below) |
| Studio web app (`apps/web`, static build) | nothing | Cloudflare Pages |
| landing page (`apps/marketing`, static) | nothing | Cloudflare Pages |

Video is the cost. Every finished short is downloaded at least once and often re-watched in
the editor; on S3-style storage that egress is the bill. R2 charges nothing for egress, which
is why [`DEVELOPMENT.md`](DEVELOPMENT.md) names it. Static sites on Pages are free and sit on the same CDN.

## The server

**Hetzner Cloud, CPX31** (4 vCPU AMD, 8 GB, 160 GB NVMe, 20 TB traffic) — about **€13/month**.
Start there, not smaller: ffmpeg and Chromium are what render minutes cost, and `make test`
alone wants two cores to finish in 80 seconds. Dedicated `CCX` or a **Hetzner AX41** bare
metal (6 cores/12 threads, ~€40) is the next step when renders queue, and is still a tenth of
the hyperscaler price for the same minutes. Pick the Singapore or Helsinki region by where
your creators are; Burmese and Thai users are closer to Singapore.

Alternatives that also work: **Oracle Cloud free tier** (4 ARM cores, 24 GB, genuinely free;
ffmpeg and Chromium both run on ARM, but it is a shared-tenancy box and capacity is often
unavailable in Asia regions) and **Contabo** (cheap, slower disks). Avoid anything that bills
egress per GB for the API host — the media never goes through the API in this design, but
the previews do.

Managed Postgres (Neon, Supabase) is fine later; on one box, Postgres on the same server is
simpler and faster, and `pg_dump` to R2 nightly is the backup.

## Before anything is public — blockers

These are not polish. Each one is a way to lose money or data on day one.

- [x] **`ANTHROPIC_API_KEY`** — replaced; authenticates.
- [x] **`/assets/{id}` needs a session now.** Sign-in sets the token as an `HttpOnly` cookie
      scoped to `/assets`, which is how a `<video src>` authenticates without a header. Assets
      still carry no owner, so any signed-in user can read any asset by id — per-owner checks
      need an owner column and are the next step, not a launch blocker for a closed beta.
- [x] **Pricing enforced** — see the table above. No checkout during the beta, by decision.
- [x] **Rate limiting on `/auth/signup` and `/auth/session`** — in the API itself
      (`api/limits.py`, #52). Cloudflare's rate rules cannot do this: `api.` is DNS-only
      because the free proxy rejects request bodies over 100 MB.
- [x] **A real `LUMINA_SECRET_KEY`.** Production refuses to start on the dev default; the live
      server runs in production mode. Generate one with
      `python -c 'import secrets; print(secrets.token_urlsafe(48))'`.

## Environment for production

```
LUMINA_ENV=production
LUMINA_SECRET_KEY=<48+ bytes>
DATABASE_URL=postgresql+asyncpg://lumina:<pw>@127.0.0.1:5432/lumina
STORAGE=s3                                          # R2; see step 2. `local` = the `media` volume
PUBLIC_BASE_URL=https://api.<yourdomain>
WEB_BASE_URL=https://app.<yourdomain>
CORS_ALLOWED_ORIGINS=https://app.<yourdomain>,https://<yourdomain>
PROVIDERS_ENABLED=<the real ones>
ANTHROPIC_API_KEY=…  GEMINI_API_KEY=…  GROQ_API_KEY=…  OPENAI_API_KEY=…
GOOGLE_CLIENT_ID/SECRET, GITHUB_CLIENT_ID/SECRET   # redirect URIs re-registered on the api domain
```

Two things that are easy to get wrong, because they were wrong here already: `WEB_BASE_URL`
must be the real app origin (production accepts it and nothing else, unlike development); and
every OAuth redirect URI must be re-registered as `https://api.<yourdomain>/auth/oauth/
<provider>/callback`. The landing page's `<meta name="lumina-app">` stays `localhost:5173` for
working on it locally: on a public host its script sends every app link to `app.` on the page's
own domain instead.

## Steps

1. **DNS on Cloudflare** (free): `<yourdomain>` → Pages (landing), `app.` → Pages (Studio),
   `api.` → an `A` record to the server's IP, **DNS only (grey cloud)**. Proxied, Cloudflare's
   free plan refuses uploads over 100 MB; Caddy does TLS for `api.` itself.
2. **Media on R2** (`STORAGE=s3`). Bucket `lumina-media`, location hint **APAC**, an
   Account API token with Object Read & Write on that bucket, and this CORS policy:
   `AllowedOrigins` the app's origin, `AllowedMethods` GET/PUT/HEAD, `AllowedHeaders` `*`,
   `ExposeHeaders` ETag, Content-Range, Content-Length, Accept-Ranges. Add a lifecycle rule
   aborting incomplete multipart uploads after 1 day.
   - Uploads go from the browser straight to R2 in 16 MB parts (signed part URLs); the
     server fetches the finished file once, to measure and transcribe it, into a local cache
     on the `media` volume (`.cache`, 40 GB, least recently used first).
   - Players and downloads fetch signed R2 links directly (`GET /assets/{id}/link`);
     `/assets/{id}` redirects to one for everything else.
   - Switching an existing install: copy what is on disk first, then flip the setting —
     `docker compose … exec api python -m lumina.state.to_r2`, then `STORAGE=s3` and
     `up -d`. Keys are the same in both places, so no database change.
   - `make test` never touches the bucket; `REAL_R2=1` runs the one test that does.
3. **Server**: Ubuntu 24.04, Docker: `apt install docker.io docker-compose-v2`. Clone the repo.
4. **Config**: `cp .env.production.example .env.production` and fill it in — the secret
   key, Postgres password, the four addresses, the R2 keys, the provider keys, the OAuth
   pairs. `.env.*` is ignored by git; it never leaves the server.
5. **Up**: `docker compose -f infra/docker/compose.prod.yml --env-file .env.production up -d --build`.
   That builds both images, runs the migrations, starts the API, both worker pools, Postgres
   and Caddy, which fetches a certificate for `api.` on its own.
6. **Check**: `curl https://api.<yourdomain>/health` → `{"status":"ok"}`;
   `curl -I https://api.<yourdomain>/assets/00000000-0000-0000-0000-000000000000` → **401**
   (media needs a session).
7. **Static sites**: `VITE_API_BASE_URL=https://api.<yourdomain> pnpm build` → `apps/web/dist`
   to Pages as `app.`; `apps/marketing/` as-is to a second Pages project as the apex. Set
   `<meta name="lumina-app">` in `apps/marketing/index.html` to `https://app.<yourdomain>`
   (the page also infers `app.` on its own domain if the tag still says localhost).
8. **OAuth**: re-register Google and GitHub redirect URIs as
   `https://api.<yourdomain>/auth/oauth/<provider>/callback`.
9. **Rate limits**: not available through Cloudflare while `api.` is DNS-only — see blocker 4.
10. **Backups**: Hetzner's server backups (+20% of the server price) cover the database and
    the media volume together; add a nightly `pg_dump` off-box when there is somewhere to put it.
11. **Monitoring**: error tracking is not wired yet (Sentry is the plan); a free uptime check
    on `GET /health`.

## Cost at launch

| | per month |
|---|---|
| Hetzner CPX22 (beta) or CPX31 | ~€8–14, +20% with backups |
| Cloudflare DNS, Pages | 0 |
| Sentry, uptime check | 0 |
| **Fixed total** | **~€13** |

Variable cost is the providers, and that is exactly what the credit pricing has to cover —
which is why the pricing blocker above is a launch blocker and not a later improvement.
