# CV Tool Behind Kong: Design

Date: 2026-12-17
Status: Approved by owner 2026-12-17

## Intent

The main goal is **learning Kong API Gateway**, specifically:

1. **Auth**: Kong checks every request for a valid login token.
2. **Rate limiting**: per-user and per-route limits enforced by Kong.
3. **Routing to multiple services**: one public entry point that fans out to several backends.

The vehicle is a CV tool the owner will also use for their own job hunting. It
must be genuinely useful, but it only needs to serve one real user, plus a
second test account for demonstrating auth and per-user limits.

## Goals

- Upload a CV (PDF or DOCX) and paste a job description, then:
  - **Score**: a match score (0–100) with reasons: matched skills, missing keywords, gaps.
  - **Rewrite**: a corrected, ATS-friendly version of the CV, downloadable as DOCX.
  - **Cover letter**: generated from the CV and job description, shown as text and downloadable.
- Every API call goes through Kong. No backend is reachable directly from outside.
- Kong config lives in git as a declarative file (`kong.yml`).
- Runs fully on a laptop with one `docker compose up`.
- Ready to deploy for free to an Oracle Cloud Always Free VM: a compose
  override file and written deploy steps. Actually going live (signup,
  domain, TLS) is a separate follow-up, not part of done.

## Non-goals

- Public sign-up for strangers, billing, multiple users at scale.
- Saving history of past CVs or results (stateless; no app database).
- Kong Enterprise features, Konnect, Kubernetes.
- Polished UI. A plain single page is fine.

## Anti-goals (failure even if it works)

- Kong is bypassed or decorative, e.g. services validate tokens themselves
  and Kong just forwards traffic. The point is that Kong does the auth and limiting.
- Uncapped AI spend. A runaway loop or leaked token must not run up a bill.
- CV contents persisted on the server or written to logs.
- The setup only works on Oracle. Local must always be the primary environment.

## Constraints (verified 2026-12-17)

- **Kong version: `kong:3.9` (open-source image).** Kong stopped publishing
  open-source images after 3.9; 3.10+ is Enterprise-only and runs degraded
  without a license. 3.9.x still receives patches (3.9.5, Nov 2026). It includes
  the `jwt`, `rate-limiting`, `pre-function`, `cors`, `acme`, and
  `request-size-limiting` plugins.
- **Kong's `jwt` plugin cannot fetch keys from a JWKS URL.** The public key
  must be pasted into the config as PEM. Key rotation is manual.
- **Use a new Supabase project.** New projects (since Oct 2025) use
  asymmetric signing keys by default; legacy projects sign user tokens with
  HS256, which would change the Kong credential.
- **Supabase (hosted) signs user tokens with ES256** and publishes the public
  key at `https://<project>.supabase.co/auth/v1/.well-known/jwks.json`.
  Supabase's anon/service keys are HS256. Kong must accept **only ES256** to
  avoid algorithm-confusion attacks.
- **Oracle Always Free**: 2 Arm OCPUs and 12 GB RAM total (cut in June 2026).
  Oracle may reclaim A1 VMs that look idle (e.g. memory use under 20%).
  Signup can be rejected for capacity. All images must support `arm64`.
- **Supabase free projects pause after about a week of inactivity**
  (to be confirmed by the builder). Unpausing is a click in the dashboard.
- **AI**: Claude API, paid per token. Expected cost: cents per CV.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **1 (chosen)** | Kong in DB-less mode (`kong.yml` in git) + hosted login (Supabase) | Fewest moving parts. Effort goes into the three Kong topics. You don't run the login server yourself. |
| 2 | Kong with Postgres, configured via Admin API, + self-hosted Keycloak | Closer to many company setups, more to learn. About twice as much to run; Keycloak takes a large share of the free VM's memory. |
| 3 | Kong Ingress Controller on k3s | Most industry-relevant, but most of the time goes to learning Kubernetes. |

The owner chose **1**. Moving to 2 later is possible without changing the services.

## Architecture

```
Browser ──HTTPS──▶ Kong (:443, only public port)
                    ├─ /            → web        (static page, no auth)
                    ├─ /api/score   → score-svc     ┐
                    ├─ /api/rewrite → rewrite-svc   ├ jwt + rate-limiting
                    └─ /api/cover   → cover-svc     ┘
Browser ──────────▶ Supabase Auth (login, issues ES256 tokens)
score/rewrite/cover-svc ──▶ Claude API
```

All services sit on a private Docker network. Only Kong publishes ports.
Serving the page through Kong keeps everything same-origin (no CORS) and
adds an unauthenticated route, so the difference between protected and
open routes can be seen.

### Kong configuration (`kong.yml`)

- **Services/routes**: one Kong service per backend; routes by path prefix
  with `strip_path` so backends see `/`.
- **Auth**: `jwt` plugin on the three `/api/*` routes. One Kong consumer
  (`supabase`) with a `jwt_secrets` credential:
  `key` = the Supabase `iss` value, `algorithm: ES256`, `rsa_public_key` =
  the PEM converted from Supabase's JWKS. Set `claims_to_verify: [exp]`
  (there is no default, so expired tokens pass without it) and
  `uri_param_names: []` so tokens are accepted only from the
  `Authorization` header.
- **Per-user identity**: every Supabase user maps to the same Kong consumer,
  so per-consumer limits can't tell users apart. Fix:
  a `pre-function` plugin (runs before `jwt`) removes any client-sent
  `X-User-Id` header and sets it from the token's `sub` claim. The `jwt`
  plugin then verifies the token, and `rate-limiting` (which runs after `jwt`)
  limits by that header. A forged token is rejected before limiting runs.
  Backends receive `X-User-Id` for logging and never trust anything else.
  The default Lua sandbox blocks `require` of `cjson`/`ngx.base64`; either
  allow them via `KONG_UNTRUSTED_LUA_SANDBOX_REQUIRES` or decode by hand.
- **Rate limits**: one `rate-limiting` instance per API route,
  `limit_by: header` (`X-User-Id`), `policy: local`. Kong OSS runs only one
  instance of a plugin per request (most specific scope wins), so limits
  cannot be stacked; each route gets its own:
  - `/api/score`: 10/minute, 50/day per user
  - `/api/rewrite`: 3/minute, 20/day per user
  - `/api/cover`: 3/minute, 20/day per user

  There is no cross-route total. `local` counters reset when Kong restarts;
  that is accepted. Moving to `policy: redis` is a later, optional step.
- **Cost ceiling (outside Kong)**: a monthly spend limit on the Anthropic
  workspace whose API key the services use. This is a billing backstop,
  not a Kong learning feature.
- **Request size**: `request-size-limiting` at 5 MB on `/api/*`.
- **TLS on Oracle**: `acme` plugin with Let's Encrypt. In DB-less mode the
  cert store must persist across restarts (in-memory `shm` would re-issue
  certs and can hit Let's Encrypt's 5-duplicates-per-week limit). Locally, plain HTTP on `localhost:8000`.

### Services

Three small Python (FastAPI) services sharing a small common package for
CV text extraction and the Claude client. Each is its own container so
Kong has three real upstreams.

- **score-svc** `POST /` (multipart: `cv` file, `job_description` text) →
  JSON `{score, matched_keywords, missing_keywords, strengths, gaps, suggestions}`.
- **rewrite-svc** `POST /` (same input) → DOCX file. Single column, standard
  headings (Summary, Experience, Education, Skills), no tables, text boxes,
  images, or headers/footers. Keeps the CV's facts; must not invent
  experience. Also returns a short list of what was changed.
- **cover-svc** `POST /` (same input, optional tone) → JSON with the letter
  text; the page offers a DOCX download.

Shared rules: read file bytes in memory only, never write CVs to disk, never
log request bodies. Nginx (inside Kong) and Starlette both spool large
uploads to temp files by default; raise Kong's `client_body_buffer_size`
and Starlette's spool threshold above the 5 MB limit. Each service has a hard `max_tokens` on Claude calls.
`ANTHROPIC_API_KEY` comes from an env file not committed to git.

### Web page

A single static page (plain HTML + JS, served by an nginx container):
Supabase login (email magic link), file upload, job description box, three
buttons, results area. It sends the Supabase access token as
`Authorization: Bearer ...`. On 401 it prompts to log in again; on 429 it
shows Kong's retry-after.

### Local and hosted

- **Local**: `docker compose up` runs kong, web, score-svc, rewrite-svc and cover-svc.
  Supabase and Claude are the only external dependencies.
- **Oracle**: the same compose file plus an override for ports 80/443 and
  `acme`. A free domain is needed for TLS (e.g. a DuckDNS subdomain); builder's call.
- Deploy is manual (`git pull && docker compose up -d`). No CI/CD.
- Hosted Kong config (domain, `acme`) is kept separate from the local
  `kong.yml` (e.g. a second declarative file); builder's call how.

## Learning exercises (part of done)

A `docs/learning.md` with short, runnable `curl` checks proving each Kong behavior:

1. No token → 401; expired/tampered token → 401; HS256 token → 401.
2. Valid token → 200; `/` works without a token.
3. User A hits the per-minute limit → 429 while user B still gets 200.
4. Client-supplied `X-User-Id` is ignored.
5. Each `/api/*` path reaches a different container (visible in logs).
6. Backends are unreachable from the host except through Kong.

## Left to the builder

- Claude model choice and prompts (default: a current Sonnet-class model;
  check the claude-api reference for model IDs).
- PDF/DOCX parsing libraries; DOCX generation.
- Header names, and response shapes beyond those above.
- Converting JWKS → PEM (a one-off script is fine).
- Free domain provider for TLS.
- Test approach for services (Claude calls mocked in tests).

## Confirmed by the owner

- Supabase as login provider.
- Python/FastAPI for services; plain HTML/JS for the page.
- Three services split by feature (score / rewrite / cover).

## Calls made by Claude (not explicitly chosen by the owner)

- Email magic-link login.
- Stateless: no database, no history.
- DOCX as the rewritten-CV format (ATS-safe and editable) instead of PDF.
- Rate-limit values per route (owner approved the layout).
- Spend cap via Anthropic console instead of Kong (owner approved).
- "Ready to deploy" rather than live on Oracle (owner approved).
- A new Supabase project (ES256 by default); restrict sign-ups to the owner's test accounts.
- `pre-function` approach for per-user limits.
