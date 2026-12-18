# Choosing the AI backend

The three services call one model provider, picked by `LLM_BACKEND` in `.env`.
After changing it, restart the services: `docker compose up -d --wait`.

| `LLM_BACKEND` | Needs | Cost | Your CV text |
|---|---|---|---|
| `fake` | nothing | free | never leaves the machine (canned answers) |
| `gemini` | `GEMINI_API_KEY` | free tier available | sent to Google; on the free tier Google may use it to improve its products |
| `anthropic` | `ANTHROPIC_API_KEY` | paid API credits | sent to Anthropic; not used for training under the API terms |

Kong, auth and rate limits work the same with every backend. Errors look the same
too: a timeout is a 504, a cut-off, failed or rate-limited answer is a 502.

## Gemini

1. Sign in at <https://aistudio.google.com>, create an API key (a Google Cloud
   project is created for you).
2. In `.env`:
   ```
   LLM_BACKEND=gemini
   GEMINI_API_KEY=<your key>
   GEMINI_MODEL=gemini-4-hydrogen
   ```
3. `docker compose up -d --wait`, then try Score on the page.

Notes:
- The service calls Gemini's Interactions API (`POST /v1beta/interactions`) with a
  JSON schema and `store: false`, so Google doesn't keep the interaction for later
  retrieval. That does not change the free-tier data-use terms above.
- Free-tier models as of 2026-12: `gemini-4-hydrogen` (default),
  `gemini-3.8-flash`, `gemini-3.5-flash-lite`. `gemini-4-carbon` and
  `gemini-4-neon` are paid-only. Check Google's pricing page; this changes often.
- Free-tier quotas are per Google Cloud project and reset at midnight Pacific.
  Hitting one gives a 502 ("The AI response was unusable") until it resets.
- Upgrading the project to a paid tier stops Google using your content to improve
  its products.
- Gemini ignores some JSON Schema keywords and may reject very complex schemas
  with HTTP 400. The CV schemas here are small.
- To see why a request got a 502 or 504, run
  `docker compose logs score-svc rewrite-svc cover-svc | grep llm_error`. The
  line names the reason (e.g. `Gemini rate limit reached`, `HTTP 400`) and never
  includes CV text. `HTTP 400` on every request usually means a wrong
  `GEMINI_API_KEY` (Google answers a bad key with 400, not 401).
