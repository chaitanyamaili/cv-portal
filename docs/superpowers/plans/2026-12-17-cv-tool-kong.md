# CV Tool Behind Kong Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A CV score / ATS-rewrite / cover-letter web tool whose three backend services sit behind Kong 3.9 OSS, which does JWT auth (Supabase ES256 tokens), per-user per-route rate limiting, and path routing.

**Architecture:** Docker Compose runs Kong (DB-less, config rendered from a Jinja template), an nginx container serving a static page, and three FastAPI services built from one Python package. Only Kong publishes ports. Services call Claude; a `LLM_BACKEND=fake` switch returns canned output so the gateway can be tested end-to-end without API spend.

**Tech Stack:** Kong `kong:3.9`, Docker Compose, Python 3.12, FastAPI, uvicorn, python-multipart, pypdf, python-docx, anthropic SDK, Jinja2, PyJWT + cryptography (tests/scripts), pytest, httpx, nginx:alpine, redis:7-alpine (Oracle only), supabase-js v2 (ESM from CDN).

**Spec:** `docs/superpowers/specs/2026-12-17-cv-tool-kong-design.md`

## Global Constraints

- Kong image is `kong:3.9` (OSS). No Enterprise plugins, no Konnect.
- Kong runs DB-less (`KONG_DATABASE=off`, `KONG_DECLARATIVE_CONFIG`).
- JWT credential `algorithm: ES256` only; `claims_to_verify: [exp]`; `uri_param_names: []`; `key_claim_name: iss`.
- Rate limits (`limit_by: header`, `header_name: X-User-Id`, `policy: local`): `/api/score` 10/min 50/day; `/api/rewrite` 3/min 20/day; `/api/cover` 3/min 20/day.
- `request-size-limiting` 5 MB on every `/api/*` route; Kong `client_body_buffer_size` 6m; Starlette multipart spool threshold 6 MB.
- Only the `kong` container publishes ports (local: `8000`). Services and web have no `ports:`.
- CV bytes/text are never written to disk and never logged. Logs carry service name, `X-User-Id`, path, status only.
- Every Claude call has a hard `max_tokens`. Model id `claude-sonnet-5-5` (env `CLAUDE_MODEL` overrides). Load the `claude-api` skill before writing `llm.py`.
- All images must have `arm64` builds (python:3.12-slim, kong:3.9, nginx:alpine, redis:7-alpine do).
- Secrets (`.env`, `web/config.js`) are gitignored.
- Git: signed commits (`git commit -S`); repo-local `user.email` must be the address on the owner's GPG signing key (see the owner's global CLAUDE.md); no `Co-Authored-By` trailer.

## Review Focus

1. **Scanned/image-only PDF** (no extractable text) → 422 "Could not read text from this CV; upload a text-based PDF or DOCX.", and no Claude call. Test in Task 1.
2. **Wrong file type** (`.doc`, `.txt`, image renamed `.pdf`) → 415 naming accepted types, detected by content not filename. Test in Task 1.
3. **Slow Claude response** (rewrite can exceed Kong's default 60 s upstream timeout) → Kong services `read_timeout: 120000`; Claude client timeout 110 s; timeout → 504 JSON. Tests in Task 2 and Task 3.
4. **Claude truncates or returns malformed output** (`stop_reason == "max_tokens"`, no tool block) → 502 JSON `{"detail": ...}`, never a stack trace. Tests in Task 2 and Task 3.
5. **Expired Supabase session in an open tab** → page reads the current session before each call; on 401 shows "Session expired — log in again". Manual check in Task 6.

---

## File Structure

```
.gitignore  .env.example  docker-compose.yml  docker-compose.test.yml  docker-compose.oracle.yml
kong/kong.yml.j2                    # declarative config template (local; oracle via flag)
kong/user_id.lua                    # pre-function body, inlined by the renderer
scripts/render_kong.py              # .env (+ --oracle) -> kong/kong.yml (gitignored)
scripts/jwks_to_pem.py              # Supabase JWKS URL -> PEM on stdout
scripts/mint_token.py               # sign a test token (learning + tests)
scripts/gateway_test.sh             # stack with test key + fake LLM, run tests/gateway
services/pyproject.toml  services/Dockerfile
services/cvtool/common/extract.py   # bytes -> text
services/cvtool/common/inputs.py    # form fields -> CVInput, HTTP errors
services/cvtool/common/llm.py       # Claude wrapper + fake backend
services/cvtool/common/docx_out.py  # structured CV / letter -> DOCX bytes
services/cvtool/common/app.py       # create_app(): health, logging, error mapping, spool size
services/cvtool/prompts.py          # system prompts + tool schemas
services/cvtool/{score,rewrite,cover}/app.py
services/tests/                     # unit tests
tests/gateway/test_gateway.py       # black-box tests through Kong
web/index.html  web/app.js  web/config.example.js
docs/learning.md  docs/deploy-oracle.md
```

---

### Task 1: Repo scaffold, CV text extraction, input handling

**Files:**
- Create: `.gitignore`, `.env.example`, `services/pyproject.toml`, `services/cvtool/__init__.py`, `services/cvtool/common/__init__.py`, `services/cvtool/common/extract.py`, `services/cvtool/common/inputs.py`
- Test: `services/tests/conftest.py`, `services/tests/test_extract.py`, `services/tests/test_inputs.py`

**Interfaces:**
- Produces:
  - `class UnsupportedFileType(Exception)`, `class NoTextFound(Exception)`
  - `extract_text(data: bytes) -> str` — sniff `%PDF-` → pypdf; zip (`PK\x03\x04`) containing `word/document.xml` → python-docx (paragraphs + table cells); else `UnsupportedFileType`. Stripped text under 50 chars → `NoTextFound`.
  - `@dataclass(frozen=True) class CVInput: cv_text: str; job_description: str`
  - `async def read_cv_input(cv: UploadFile, job_description: str) -> CVInput` — `HTTPException(415, "Unsupported file type. Upload a PDF or DOCX.")`; `HTTPException(422, "Could not read text from this CV; upload a text-based PDF or DOCX.")`; `HTTPException(422, "Job description is empty.")` after strip.
  - conftest fixtures `docx_cv_bytes`, `text_pdf_bytes`, `blank_pdf_bytes` (built in memory; text PDF may be a tiny checked-in file under `services/tests/fixtures/` containing only dummy text).

- [ ] **Step 1:** `git init -b main`; set repo-local `user.email` per Global Constraints. `.gitignore`: `.env`, `kong/kong.yml`, `kong/*.pem`, `web/config.js`, `__pycache__/`, `.venv/`, `.pytest_cache/`. `.env.example` keys: `ANTHROPIC_API_KEY=`, `CLAUDE_MODEL=claude-sonnet-5-5`, `LLM_BACKEND=anthropic`, `JWT_ISSUER=`, `JWT_PUBLIC_KEY_FILE=kong/jwt_public.pem`, `ACME_DOMAIN=`, `ACME_EMAIL=`. `pyproject.toml`: package `cvtool`, runtime deps from Tech Stack, `dev` extra `[pytest, pytest-asyncio, httpx, PyJWT, cryptography]`.
- [ ] **Step 2: Write failing tests.** `test_extract.py`:
  - `test_docx_text_extracted`: `"Senior Python Engineer" in extract_text(docx_cv_bytes)`
  - `test_pdf_text_extracted`: same for `text_pdf_bytes`
  - `test_blank_pdf_raises_no_text`: `NoTextFound`
  - `test_plain_text_rejected`: `extract_text(b"hello " * 50)` → `UnsupportedFileType`
  - `test_png_named_pdf_rejected`: `b"\x89PNG\r\n\x1a\n" + b"0" * 100` → `UnsupportedFileType`
  - `test_random_zip_rejected`: zip without `word/document.xml` → `UnsupportedFileType`

  `test_inputs.py` (`UploadFile(file=io.BytesIO(...), filename="x")`): text bytes → 415; blank PDF → 422 with the exact message; JD `"   "` → 422 "Job description is empty."; valid → `CVInput` with stripped JD.
- [ ] **Step 3:** `cd services && pip install -e '.[dev]' && pytest -q` → FAIL (imports).
- [ ] **Step 4:** Implement `extract.py`, `inputs.py`.
- [ ] **Step 5:** `pytest -q` → pass.
- [ ] **Step 6:** `git add -A && git commit -S -m "feat: scaffold repo and CV text extraction"`

---

### Task 2: Claude wrapper and DOCX builders

**Files:**
- Create: `services/cvtool/common/llm.py`, `services/cvtool/common/docx_out.py`
- Test: `services/tests/test_llm.py`, `services/tests/test_docx_out.py`

**Interfaces:**
- Produces:
  - `class LLMError(Exception)`; `class LLMTimeout(LLMError)`
  - `def complete_json(*, tool_name: str, schema: dict, system: str, user: str, max_tokens: int) -> dict` — forces one tool call (`tool_choice={"type": "tool", "name": tool_name}`), returns its `input`. `LLMError` on `stop_reason == "max_tokens"`, no `tool_use` block, or `anthropic.APIError`; `LLMTimeout` on `anthropic.APITimeoutError`. Client created lazily once, `timeout=110`, model from `CLAUDE_MODEL`.
  - `LLM_BACKEND=fake` → `copy.deepcopy(FAKE_RESPONSES[tool_name])`, no network. Keys `"score_cv"`, `"rewrite_cv"`, `"write_cover_letter"`, shaped per Task 3 schemas.
  - `@dataclass Role(title: str, company: str, dates: str, bullets: list[str])`, `@dataclass Degree(name: str, school: str, dates: str)`, `@dataclass StructuredCV(name: str, contact: str, summary: str, experience: list[Role], education: list[Degree], skills: list[str])`, `StructuredCV.from_dict(d: dict) -> StructuredCV`
  - `def cv_to_docx(cv: StructuredCV) -> bytes` — name as Title, contact line, Heading 1s exactly `Summary`, `Experience`, `Education`, `Skills`; bullets use `List Bullet`. No tables, images, text boxes, headers, footers.
  - `def letter_to_docx(text: str) -> bytes` — one paragraph per blank-line-separated block.

- [ ] **Step 1: Write failing tests.** `test_llm.py` (monkeypatch the module client with a stub whose `messages.create` returns or raises):
  - `test_returns_tool_input`: stub returns `stop_reason="tool_use"`, one `tool_use` block `input={"score": 70}` → `{"score": 70}`; stub saw the passed `max_tokens` and `tool_choice`
  - `test_max_tokens_stop_raises` → `LLMError`
  - `test_no_tool_block_raises` → `LLMError`
  - `test_timeout_raises_llmtimeout`: stub raises `anthropic.APITimeoutError(request=httpx.Request("POST", "https://x"))` → `LLMTimeout`
  - `test_fake_backend_no_network`: `LLM_BACKEND=fake`, stub raises if called → result has key `"score"`

  `test_docx_out.py` (reopen with `docx.Document(io.BytesIO(...))`):
  - `test_headings_in_order`: Heading 1 texts == `["Summary", "Experience", "Education", "Skills"]`
  - `test_ats_safe`: no tables, no inline shapes, all section headers/footers have no non-empty paragraph
  - `test_bullets_present`: every role bullet is a `List Bullet` paragraph
  - `test_letter_paragraphs`: `"a\n\nb"` → non-empty paragraphs `["a", "b"]`
- [ ] **Step 2:** Run those two files → FAIL.
- [ ] **Step 3:** Load the `claude-api` skill; implement `llm.py`; implement `docx_out.py`.
- [ ] **Step 4:** Tests pass.
- [ ] **Step 5:** Commit `feat: add Claude wrapper and ATS-safe DOCX builders`.

---

### Task 3: App factory and the three services

**Files:**
- Create: `services/cvtool/common/app.py`, `services/cvtool/prompts.py`, `services/cvtool/{score,rewrite,cover}/{__init__,app}.py`
- Test: `services/tests/test_services.py`

**Interfaces:**
- Consumes: `read_cv_input`, `CVInput` (Task 1); `complete_json`, `LLMError`, `LLMTimeout`, `StructuredCV`, `cv_to_docx`, `letter_to_docx` (Task 2).
- Produces (paths as backends see them; Kong strips the prefix):
  - `create_app(name: str) -> FastAPI`: sets `starlette.formparsers.MultiPartParser.spool_max_size = 6 * 1024 * 1024`; `GET /health` → `{"service": name}`; `LLMTimeout` → 504 `{"detail": "The AI took too long. Try again."}`; other `LLMError` → 502 `{"detail": "The AI response was unusable. Try again."}`; middleware logs `service=<name> user=<X-User-Id or -> path=<path> status=<code>` only.
  - score `POST /` (form `cv`, `job_description`) → `{score: int 0..100, matched_keywords, missing_keywords, strengths, gaps, suggestions: list[str]}`; tool `score_cv`; `max_tokens=2000`; clamp score.
  - rewrite `POST /` → `{changes: list[str], docx_base64: str, filename: "cv-ats.docx"}`; tool `rewrite_cv` = `StructuredCV` fields + `changes`; `max_tokens=6000`; system prompt forbids adding employers, titles, dates, degrees or skills not in the CV.
  - cover `POST /` (+ optional form `tone`, default `"professional"`) → `{letter: str, docx_base64: str, filename: "cover-letter.docx"}`; tool `write_cover_letter` `{letter: str}`; `max_tokens=2000`.
  - Run: `uvicorn cvtool.<name>.app:app --host 0.0.0.0 --port 8080`.

- [ ] **Step 1: Write failing tests** (`TestClient`, `LLM_BACKEND=fake`, conftest fixtures):
  - `test_health_names_service[score|rewrite|cover]`
  - `test_score_shape`: exactly the six keys; `0 <= score <= 100`
  - `test_score_clamped`: patched `complete_json` returns score 140 → 100
  - `test_rewrite_returns_docx`: decoded DOCX has the four headings; `changes` is a list
  - `test_cover_returns_letter_and_docx`
  - `test_bad_file_415`, `test_blank_pdf_422` (one service is enough; shared code)
  - `test_blank_pdf_no_llm_call`: patched `complete_json` asserts not called
  - `test_llm_timeout_504`, `test_llm_error_502`: body has `detail`, no `"Traceback"`
  - `test_log_has_no_cv_text` (caplog): CV containing `SECRET-MARKER-123` never appears in logs; a record contains `user=u-1` when `X-User-Id: u-1` sent
- [ ] **Step 2:** `pytest -q` → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** All tests pass.
- [ ] **Step 5:** Commit `feat: add score, rewrite and cover services`.

---

### Task 4: Containers and local Compose (no Kong yet)

**Files:**
- Create: `services/Dockerfile`, `docker-compose.yml`, `web/index.html` (placeholder containing "CV tool"; replaced in Task 6)

**Interfaces:**
- Produces: compose services `score-svc`, `rewrite-svc`, `cover-svc` (one image, different `command`, port 8080, `env_file: .env`, healthcheck on `/health` via `python -c "import urllib.request..."`), `web` (`nginx:alpine`, `./web` mounted read-only at `/usr/share/nginx/html`). All on network `internal`; none has `ports:`.

- [ ] **Step 1:** Write `Dockerfile` (`python:3.12-slim`, non-root user, `pip install .`) and compose file.
- [ ] **Step 2:** `cp .env.example .env`, set `LLM_BACKEND=fake`; `docker compose up -d --build --wait` → all healthy.
- [ ] **Step 3:** `docker compose exec web wget -qO- http://score-svc:8080/health` → `{"service":"score"}` (repeat for rewrite, cover).
- [ ] **Step 4:** `curl -s -o /dev/null -w '%{http_code}' localhost:8080/health` → `000`.
- [ ] **Step 5:** `docker compose down`; commit `build: containerize services and web`.

---

### Task 5: Kong — routing, JWT auth, per-user rate limits, gateway tests

**Files:**
- Create: `kong/kong.yml.j2`, `kong/user_id.lua`, `scripts/render_kong.py`, `scripts/jwks_to_pem.py`, `scripts/mint_token.py`, `scripts/gateway_test.sh`, `docker-compose.test.yml`, `tests/gateway/test_gateway.py`
- Modify: `docker-compose.yml` (add `kong`)

**Interfaces:**
- Consumes: compose names/ports (Task 4); `/health` and `POST /` (Task 3).
- Produces:
  - `render_kong.py [--env .env] [--oracle] [--out kong/kong.yml]` — reads `JWT_ISSUER` and the PEM at `JWT_PUBLIC_KEY_FILE`, inlines `kong/user_id.lua`, renders the template. No `acme` unless `--oracle` (Task 7).
  - `jwks_to_pem.py <jwks_url>` — prints PEM for the first key with `"alg": "ES256"`; non-zero exit if none.
  - `mint_token.py --key <pem> --iss <iss> --sub <sub> [--alg ES256|HS256] [--exp-seconds N]` — prints a token (HS256 uses the file bytes as secret, to demonstrate alg confusion is refused).
  - Kong entities (`_format_version: "3.0"`):
    - services `web` → `http://web:80`; `score`/`rewrite`/`cover` → `http://<name>-svc:8080`, each `read_timeout: 120000`
    - routes `web` `["/"]`; `score` `["/api/score"]`, `rewrite` `["/api/rewrite"]`, `cover` `["/api/cover"]`, `strip_path: true`
    - consumer `supabase`, `jwt_secrets: [{key: <JWT_ISSUER>, algorithm: ES256, rsa_public_key: <PEM>}]`
    - on each API route: `pre-function` (`access: [<user_id.lua>]`), `jwt` (Global Constraints settings), `rate-limiting` (Global Constraints values, `fault_tolerant: false`), `request-size-limiting` (`allowed_payload_size: 5`, `size_unit: megabytes`)
  - compose `kong`: `image: kong:3.9`; env `KONG_DATABASE=off`, `KONG_DECLARATIVE_CONFIG=/kong/kong.yml`, `KONG_UNTRUSTED_LUA_SANDBOX_REQUIRES=cjson.safe`, `KONG_NGINX_HTTP_CLIENT_BODY_BUFFER_SIZE=6m`, `KONG_PROXY_LISTEN=0.0.0.0:8000`, `KONG_ADMIN_LISTEN=127.0.0.1:8001`; `ports: ["8000:8000"]`; mounts `./kong/kong.yml:/kong/kong.yml:ro`.

`kong/user_id.lua` — the one body the plan fixes, because header handling here is security-relevant. Decoding without verifying is safe because `jwt` (priority 1450) verifies the same token before `rate-limiting` (910) reads the header:

```lua
local cjson = require "cjson.safe"
kong.service.request.clear_header("X-User-Id")
local auth = kong.request.get_header("authorization")
local token = auth and auth:match("^[Bb]earer%s+(%S+)$")
local payload = token and token:match("^[^.]+%.([^.]+)%.[^.]+$")
if not payload then return end
payload = payload:gsub("-", "+"):gsub("_", "/")
payload = payload .. string.rep("=", (4 - #payload % 4) % 4)
local claims = cjson.decode(ngx.decode_base64(payload) or "")
if type(claims) == "table" and type(claims.sub) == "string" then
  kong.service.request.set_header("X-User-Id", claims.sub)
end
```

If `rate-limiting` turns out not to see the header set this way (it reads the client request header), the test `test_spoofed_user_header_ignored` will fail; fix by also calling `ngx.req.set_header` / `ngx.req.clear_header` and keep the test.

`gateway_test.sh`: make an ES256 key pair in a `mktemp -d` dir; temp env with `JWT_ISSUER=test-issuer` and that PEM; render to `kong/kong.yml`; `docker compose -f docker-compose.yml -f docker-compose.test.yml up -d --build --wait`; `GW_URL=http://localhost:8000 GW_PRIVATE_KEY=<path> GW_PUBLIC_KEY=<path> GW_ISS=test-issuer pytest tests/gateway -q`; `trap` → `docker compose down`. `docker-compose.test.yml` only sets `LLM_BACKEND=fake` on the three services.

- [ ] **Step 1: Write failing gateway tests** (httpx; tokens minted with PyJWT; distinct `sub` per test):
  - `test_web_root_no_token`: `GET /` → 200, contains "CV tool"
  - `test_no_token_401[score|rewrite|cover]` on `/api/<n>/health`
  - `test_expired_token_401`, `test_tampered_token_401` (flip a signature char), `test_wrong_issuer_401`
  - `test_hs256_token_401`: HS256 signed with the public PEM bytes, same `iss`
  - `test_token_in_query_param_rejected`: `?jwt=<valid>`, no header → 401
  - `test_routing[score|rewrite|cover]`: valid token → `{"service": "<n>"}`
  - `test_rewrite_per_user_minute_limit`: user `a` 3× → 200, 4th → 429 with `Retry-After`; user `b` → 200
  - `test_spoofed_user_header_ignored`: user `c` uses 3 on `/api/cover/health`; 4th with `X-User-Id: someone-else` → 429
  - `test_limits_are_per_route`: after `a` is limited on rewrite, `/api/score/health` as `a` → 200
  - `test_oversize_upload_413`: 6 MB multipart to `/api/score` → 413
  - `test_full_post_through_kong`: DOCX + JD to `/api/score` → 200 with `score`
- [ ] **Step 2:** `scripts/gateway_test.sh` → FAIL (no Kong).
- [ ] **Step 3:** Implement template, Lua, scripts, kong service.
- [ ] **Step 4:** `scripts/gateway_test.sh` → all pass.
- [ ] **Step 5:** `docker compose run --rm kong kong config parse /kong/kong.yml` → `parse successful`.
- [ ] **Step 6:** Commit `feat: put Kong in front with JWT auth, per-user limits and routing`.

---

### Task 6: Web page with Supabase login

**Files:**
- Create: `web/index.html` (replace placeholder), `web/app.js`, `web/config.example.js`

**Interfaces:**
- Consumes: Kong routes and response shapes (Tasks 3, 5).
- Produces: `web/config.js` (gitignored): `window.CVTOOL_CONFIG = { supabaseUrl, supabaseKey }` (publishable key; public by design).

Behavior: `createClient` from `https://esm.sh/@supabase/supabase-js@2`. Logged out: email + "Send magic link" via `signInWithOtp({ email, options: { shouldCreateUser: false, emailRedirectTo: location.origin } })`. Logged in: email, Log out, "Copy access token" (for `docs/learning.md`), file input (`.pdf,.docx`), JD textarea, tone select, buttons Score / Rewrite / Cover letter. Before each call: `supabase.auth.getSession()` → `Authorization: Bearer <access_token>`. Status handling: 401 → "Session expired — log in again" + show login; 429 → "Rate limit reached. Try again in N seconds." (`Retry-After`); 413 → "File is larger than 5 MB."; 415/422/502/504 → show `detail`. Downloads from `docx_base64` via Blob (`application/vnd.openxmlformats-officedocument.wordprocessingml.document`). Render model output with `textContent` only.

- [ ] **Step 1:** Create a new Supabase project; disable public sign-ups; add two users (owner + test); add `http://localhost:8000` to redirect URLs; confirm signing keys are ES256.
- [ ] **Step 2:** `python scripts/jwks_to_pem.py https://<ref>.supabase.co/auth/v1/.well-known/jwks.json > kong/jwt_public.pem`; `.env`: `JWT_ISSUER=https://<ref>.supabase.co/auth/v1` (confirm against a real token's `iss`), real `ANTHROPIC_API_KEY`, `LLM_BACKEND=anthropic`; `python scripts/render_kong.py`; `docker compose up -d --build --wait`.
- [ ] **Step 3:** Implement the page.
- [ ] **Step 4: Manual checks** at `http://localhost:8000` (record results in the commit body):
  - magic-link login works; an unlisted email gets no link
  - Score with a real CV + JD shows score and lists
  - Rewrite downloads a DOCX that opens with the four headings and no invented roles
  - Cover letter shows text and downloads
  - 4 Rewrites within a minute → rate-limit message with seconds
  - Corrupt the stored token in `localStorage`, click Score → "Session expired" message
  - `docker compose logs score-svc` shows `user=<uuid>` and no CV text
- [ ] **Step 5:** Owner sets a monthly spend limit on the Anthropic workspace in the console.
- [ ] **Step 6:** Commit `feat: add web page with Supabase login`.

---

### Task 7: Learning guide and Oracle deploy readiness

**Files:**
- Create: `docs/learning.md`, `docs/deploy-oracle.md`, `docker-compose.oracle.yml`
- Modify: `kong/kong.yml.j2` (`{% if oracle %}` acme block), `scripts/render_kong.py` (`--oracle` requires `ACME_DOMAIN`, `ACME_EMAIL`)

**Interfaces:**
- Consumes: `mint_token.py`, `render_kong.py`, `gateway_test.sh` key generation (Task 5).
- Produces:
  - `--oracle` adds global `acme`: `account_email`, `domains: [<ACME_DOMAIN>]`, `tos_accepted: true`, `storage: redis`, `storage_config.redis: {host: redis, port: 6379}`.
  - `docker-compose.oracle.yml`: kong `ports: ["80:8000", "443:8443"]`, `KONG_PROXY_LISTEN=0.0.0.0:8000, 0.0.0.0:8443 ssl`; `redis:7-alpine` with `--appendonly yes` and a named volume.

- [ ] **Step 1:** Write `docs/learning.md`: the spec's six exercises as copy-paste `curl` blocks against `localhost:8000`, each with its expected status. Tokens come from the page's "Copy access token" or from `mint_token.py` in test-key mode (document how to switch). Exercise 5: `docker compose logs -f score-svc rewrite-svc cover-svc`. Exercise 6: `curl localhost:8080` → connection refused. After each, a two-line "what Kong did", including plugin order by priority: pre-function (1000000) → jwt (1450) → request-size-limiting (951) → rate-limiting (910). End with next steps: `policy: redis`; Postgres + decK (spec Approach 2).
- [ ] **Step 2:** Run every `curl` in `learning.md` against the local stack in test-key mode; each matches its stated status.
- [ ] **Step 3:** Implement `--oracle` and the override. Verify: `python scripts/render_kong.py --oracle --out "$TMPDIR/k.yml"` with dummy domain/email, then `docker run --rm -v "$TMPDIR/k.yml:/k.yml:ro" kong:3.9 kong config parse /k.yml` → `parse successful`; `docker compose -f docker-compose.yml -f docker-compose.oracle.yml config -q` → exit 0.
- [ ] **Step 4:** Write `docs/deploy-oracle.md`: Always Free limits (2 OCPU / 12 GB, A1.Flex arm64 Ubuntu); signup capacity caveat; idle-reclaim (memory < 20%) and options; open 80/443 in the VCN security list **and** the instance iptables; install Docker; free DuckDNS domain → VM IP; `.env`; `render_kong.py --oracle`; `docker compose -f docker-compose.yml -f docker-compose.oracle.yml up -d --wait`; add the domain to Supabase redirect URLs and `web/config.js`; update flow (`git pull` then the same `up`); Supabase free-project pause; Anthropic spend-limit reminder.
- [ ] **Step 5:** Commit `docs: add Kong learning exercises and Oracle deploy guide`.
