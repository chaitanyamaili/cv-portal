# Real Supabase setup

Test-key mode (see [learning.md](learning.md)) needs no Supabase. Do this once
to log in for real. The same steps apply to the Oracle deployment
([deploy-oracle.md](deploy-oracle.md)).

1. **Create a new Supabase project** (free plan is fine). Keep it dedicated to
   this tool.
2. **Disable public sign-ups and anonymous sign-ins.** Authentication >
   Sign In / Providers: turn off "Allow new users to sign up" and "Allow
   anonymous sign-ins". Why it matters: Kong accepts any authenticated user
   of the project, and each user gets their own rate-limit quota, so every
   extra account is more Claude spend. Kong also refuses anonymous tokens
   (`role` must be `authenticated`, `is_anonymous` not true), but sign-ups
   off is the control that limits who can be a user at all.
3. **Add the two users** (owner and a test user): Authentication > Users >
   Add user, with "Auto confirm" on. The page signs in with `shouldCreateUser:
   false`, so only these accounts can log in.
4. **Redirect URLs.** Authentication > URL Configuration: add
   `http://localhost:8000`, and later your Oracle domain
   (`https://my-cv-tool.duckdns.org`). The page sends
   `emailRedirectTo: location.origin`.
5. **Confirm JWT signing keys are ES256.** Project Settings > JWT Keys: the
   current key must be ECC (P-256) / ES256. Kong's credential is pinned to
   ES256 and will reject anything else.
6. **Export the public key for Kong** (needs PyJWT and cryptography; the
   `services` venv has them, or see the venv in deploy-oracle.md):

   ```bash
   services/.venv/bin/python scripts/jwks_to_pem.py \
     https://<ref>.supabase.co/auth/v1/.well-known/jwks.json > kong/jwt_public.pem
   ```

7. **Set the issuer** in `.env`: `JWT_ISSUER=https://<ref>.supabase.co/auth/v1`.
   Confirm it against a real token: log in on the page, copy the access
   token from the browser's local storage, decode the payload (for example
   paste it into jwt.io, or `cut -d. -f2 | base64 -d`) and check `iss` is
   exactly that string. Also check `role` is `authenticated`.
8. **Page config:** `cp web/config.example.js web/config.js` and fill in the
   project URL and publishable key. It is gitignored.
9. **Render and start:** `services/.venv/bin/python scripts/render_kong.py`
   then `docker compose up -d --build --wait`.
10. **Anthropic spend limit.** In the Anthropic console, set a monthly spend
    limit on the workspace the API key belongs to. Kong's rate limits cap
    requests per user; only the console limit caps the bill.

## Time real rewrites before relying on them

The rewrite call is not streamed. The service's Claude client times out at
100 s and Kong's `read_timeout` is 120 s, and neither has been measured against
a real rewrite. Run 3 to 5 real rewrites with realistic CVs and note the
times. If any come near 100 s, lower the model effort, or switch the call to
streaming and raise Kong's `read_timeout`.
