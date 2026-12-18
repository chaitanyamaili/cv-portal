# cv-portal

A small web tool that **scores a CV against a job description**, **rewrites the
CV as an ATS-friendly DOCX**, and **writes a cover letter**, built mainly as a
hands-on way to learn the **Kong API Gateway**.

Kong sits in front of everything and does the work a gateway is for:

- **Auth:** verifies Supabase login tokens (ES256 JWT) before any request reaches a service.
- **Rate limiting:** per user and per route, so one user can't run up the AI bill.
- **Routing:** `/api/score`, `/api/rewrite` and `/api/cover` each go to their own service; `/` serves the web page.

```
                     ┌───────────────────────── Kong 3.9 (DB-less) ─────────────────────────┐
 browser ──HTTPS──▶  │ pre-function (user id) → jwt → request-size-limiting → rate-limiting │
 (Supabase login)    └───────┬──────────────┬──────────────┬──────────────┬─────────────────┘
                             │ /            │ /api/score   │ /api/rewrite │ /api/cover
                             ▼              ▼              ▼              ▼
                           web          score-svc     rewrite-svc     cover-svc
                         (nginx)        (FastAPI)      (FastAPI)      (FastAPI)
                                             └──────────────┴──────────────┴──▶ Gemini / Claude
```

Only Kong publishes a port. The services and the web container sit on an
internal Docker network and can't be reached any other way.

## What it does

| Page button | Route | Result | Limit per user |
|---|---|---|---|
| Score | `/api/score` | 0–100 score, matched / missing keywords, strengths, gaps, suggestions | 10/min, 50/day |
| Rewrite | `/api/rewrite` | ATS-safe DOCX (Summary, Experience, Education, Skills) + list of changes | 3/min, 20/day |
| Cover letter | `/api/cover` | Letter text + DOCX, in one of four tones | 3/min, 20/day |

Uploads: PDF (text-based, not scanned) or DOCX, up to 5 MB. CV text over
60,000 characters or a job description over 20,000 is rejected before any AI
call. CV text is never written to disk or logged.

## Choose an AI backend

Set `LLM_BACKEND` in `.env`. Details in [docs/llm-backends.md](docs/llm-backends.md).

| `LLM_BACKEND` | Cost | Note |
|---|---|---|
| `fake` | free | Canned answers, no network. Enough to learn Kong. |
| `gemini` | free tier | `GEMINI_API_KEY` from aistudio.google.com. `GEMINI_MODEL=gemini-3.5-flash-lite` is the one tested working; free-tier content may be used by Google to improve its products. |
| `anthropic` | paid API credits | `ANTHROPIC_API_KEY` from console.anthropic.com (a claude.ai subscription doesn't include API use). Set a monthly spend limit. |

## Quick start: learn Kong (no accounts needed)

Needs Docker with Compose ≥ 2.24, Python 3.12, `openssl`, and
[uv](https://docs.astral.sh/uv/) (or plain `python -m venv`).

```bash
git clone git@github.com:chaitanyamaili/cv-portal.git && cd cv-portal
uv venv -p 3.12 services/.venv
uv pip install --python services/.venv -e 'services[dev]'
cp -n .env.example .env
bash scripts/gateway_test.sh      # brings the stack up with a throwaway key, runs 27 gateway tests, tears down
```

Then work through **[docs/learning.md](docs/learning.md)**: six copy-paste
`curl` exercises (401s, per-user 429s, spoofed headers, routing, network
isolation) with a short "what Kong did" after each.

## Run it for real

1. **Supabase login:** follow [docs/supabase-setup.md](docs/supabase-setup.md).
   Turning off public **and** anonymous sign-ups matters: every project user gets their own AI quota.
2. **AI backend:** set `LLM_BACKEND` and its key in `.env` (table above).
3. **Start:**
   ```bash
   services/.venv/bin/python scripts/render_kong.py   # .env + kong/kong.yml.j2 → kong/kong.yml
   docker compose up -d --build --wait
   ```
4. Open <http://localhost:8000>, log in with the magic link, upload a CV.

After changing `.env`, re-run `docker compose up -d --wait`. After changing
`JWT_*` settings, re-run `render_kong.py` first.

## Deploy (Oracle Cloud Always Free)

[docs/deploy-oracle.md](docs/deploy-oracle.md) covers the arm64 VM, firewall,
a free DuckDNS domain and Let's Encrypt via Kong's `acme` plugin:

```bash
services/.venv/bin/python scripts/render_kong.py --oracle   # needs ACME_DOMAIN, ACME_EMAIL
docker compose -f docker-compose.yml -f docker-compose.oracle.yml up -d --wait
```

In Oracle mode Kong serves 80/443 only, redirects HTTP to HTTPS (except the
ACME challenge path), and keeps port 8000 closed. The certificate step has not
yet been run end to end.

## Project layout

```
kong/kong.yml.j2        Kong declarative config template (routes, plugins, limits, acme)
kong/user_id.lua        pre-function: derive X-User-Id from the token's sub, fail closed
scripts/render_kong.py  render the template from .env (--oracle for the VM)
scripts/jwks_to_pem.py  Supabase JWKS → PEM for Kong's jwt plugin
scripts/mint_token.py   mint test tokens (ES256, or HS256 to show alg confusion is refused)
scripts/gateway_test.sh run the gateway tests against a throwaway key pair
services/cvtool/        FastAPI services: score/, rewrite/, cover/, shared code in common/
web/                    static page (plain HTML/JS, Supabase magic-link login)
tests/gateway/          end-to-end tests through Kong
docs/                   learning exercises, Supabase setup, AI backends, Oracle deploy
```

## Tests

```bash
cd services && .venv/bin/pytest -q    # 71 unit tests, no network
bash scripts/gateway_test.sh          # 27 gateway tests through a real Kong
```

`gateway_test.sh` overwrites `kong/kong.yml` with a test-key config; re-run
`render_kong.py` afterwards to log in with Supabase again.

## Configuration (`.env`)

| Variable | Used by | Meaning |
|---|---|---|
| `LLM_BACKEND` | services | `fake`, `gemini` or `anthropic` |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | services | Gemini key and model |
| `ANTHROPIC_API_KEY`, `CLAUDE_MODEL` | services | Claude key and model (default `claude-sonnet-5-5`) |
| `JWT_ISSUER` | render_kong.py | Supabase issuer, `https://<ref>.supabase.co/auth/v1` |
| `JWT_PUBLIC_KEY_FILE` | render_kong.py | PEM from `jwks_to_pem.py` (default `kong/jwt_public.pem`) |
| `ACME_DOMAIN`, `ACME_EMAIL` | render_kong.py `--oracle` | domain and contact for Let's Encrypt |

The page reads `web/config.js` (copy `web/config.example.js`): your Supabase URL
and publishable key. `.env`, `web/config.js`, `kong/kong.yml` and `kong/*.pem`
are gitignored.

## Design notes

The design spec and implementation plan are in
[docs/superpowers/](docs/superpowers/). Kong OSS 3.9 is used because it's the
last open-source image; 3.10+ is Enterprise-only.
