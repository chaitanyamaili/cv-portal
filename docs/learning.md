# Kong learning exercises

Six short checks that prove what Kong does in this project. Everything runs
against `localhost:8000`. None of the commands call Claude: every `/api/<name>/health`
route works through Kong with a token, so the exercises are free.

## What Kong does to a request

For an `/api/*` request the plugins run in priority order (highest first):

| Order | Plugin | Priority | Job |
|---|---|---|---|
| 1 | `pre-function` (`kong/user_id.lua`) | 1000000 | Clears any client `X-User-Id` (and `X_User_Id`-style spellings), returns 401 unless `Authorization` is exactly `Bearer <jwt>` whose claims have a `sub`, `role` of `authenticated` and no `is_anonymous: true` (so the project's anon key and anonymous sign-ins are refused), then sets `X-User-Id` from `sub` |
| 2 | `jwt` | 1450 | Verifies ES256 signature, `exp`, and that `iss` matches the stored key |
| 3 | `request-size-limiting` | 951 | Rejects bodies over 5 MB with 413 |
| 4 | `rate-limiting` | 910 | Counts per `X-User-Id`; 429 with `Retry-After` |

Limits: score 10/min 50/day, rewrite 3/min 20/day, cover 3/min 20/day.
`/` (the web page) has no plugins, so it needs no token.

## Setup: test-key mode

Test-key mode makes Kong trust a throwaway key pair you hold, so you can mint
any token you like. No Supabase needed. Run from the repo root.

```bash
cp -n .env.example .env     # compose reads .env; the services run with LLM_BACKEND=fake below, so no API key is needed
export K=$(mktemp -d)
export COMPOSE_FILE=docker-compose.yml:docker-compose.test.yml
openssl ecparam -name prime256v1 -genkey -noout -out $K/private.pem
openssl ec -in $K/private.pem -pubout -out $K/public.pem
printf 'JWT_ISSUER=test-issuer\nJWT_PUBLIC_KEY_FILE=%s\n' $K/public.pem > $K/env
services/.venv/bin/python scripts/render_kong.py --env $K/env --out kong/kong.yml
docker compose up -d --build --wait
```

`docker-compose.test.yml` sets `LLM_BACKEND=fake` on the services (no Claude
calls). `COMPOSE_FILE` makes later `docker compose` commands in this shell use
both files. Helpers used below:

```bash
tok() { services/.venv/bin/python scripts/mint_token.py --key $K/private.pem --iss test-issuer --sub "$@"; }
code() { curl -s -o /dev/null -w '%{http_code}\n' "$@"; }
U=http://localhost:8000
```

`mint_token.py` puts `role: authenticated` in every token; pass `--role anon` to see
Kong refuse one.

To switch back to real Supabase login (setup: [supabase-setup.md](supabase-setup.md)): `unset COMPOSE_FILE`, then
`services/.venv/bin/python scripts/render_kong.py` (reads your real `.env`) and
`docker compose up -d --force-recreate kong`.

Rate-limit counters live in Kong's memory. To reset them, run
`docker compose restart kong`, or just use a new user name.

## 1. No token, bad token, wrong algorithm: 401

```bash
# no token -> 401
code $U/api/score/health

# expired token -> 401
code -H "Authorization: Bearer $(tok alice --exp-seconds -60)" $U/api/score/health

# tampered token (bob's payload, alice's signature) -> 401
A=$(tok alice); B=$(tok bob)
code -H "Authorization: Bearer $(echo $B | cut -d. -f1,2).$(echo $A | cut -d. -f3)" $U/api/score/health

# HS256 token signed with the public key as the secret (alg confusion) -> 401
code -H "Authorization: Bearer $(tok alice --alg HS256 --key $K/public.pem)" $U/api/score/health
```

Expected: `401` four times.

What Kong did: `pre-function` rejects a missing or malformed header; for the
others `jwt` fails the `exp` check or the signature check. The credential is
pinned to `algorithm: ES256`, so an HS256 token never verifies, even though
the attacker used the real public key as the HMAC secret.

## 2. Valid token: 200; the web page needs no token

```bash
# valid token -> 200
code -H "Authorization: Bearer $(tok alice)" $U/api/score/health

# the web page, no token -> 200
code $U/

# see what the service answered
curl -s -H "Authorization: Bearer $(tok alice)" $U/api/score/health
```

Expected: `200`, `200`, then `{"service":"score"}`.

What Kong did: the signature, `exp` and `iss` all checked out, so the request
went on to the size and rate checks, then to `score-svc`. The `/` route has no
plugins and goes straight to the `web` container.

## 3. Per-user rate limit: A gets 429, B still gets 200

`/api/rewrite` allows 3 per minute per user.

```bash
RA=rate-a-$RANDOM; RB=rate-b-$RANDOM
for i in 1 2 3 4; do code -H "Authorization: Bearer $(tok $RA)" $U/api/rewrite/health; done
# user B, same route, same minute
code -H "Authorization: Bearer $(tok $RB)" $U/api/rewrite/health
# the 429 carries Retry-After
curl -si -H "Authorization: Bearer $(tok $RA)" $U/api/rewrite/health | grep -iE '^(HTTP|retry-after)'
```

Expected: `200 200 200 429`, then `200` for B, then a `429` status line and a `Retry-After` header.

What Kong did: `pre-function` copied each token's `sub` into `X-User-Id`;
`rate-limiting` (`limit_by: header`) keeps a separate counter per value, so A
hitting the limit does not touch B.

## 4. A client-supplied X-User-Id is ignored

Spoofing a different user should not dodge the limit, and should not blame
someone else. Stay under the limit here: a request Kong answers with 429 never
reaches the service, so it cannot show what the service saw.

```bash
SA=spoof-a-$RANDOM
# a spoofed header, two spellings, both still under the limit (3/min) -> 200
code -H "Authorization: Bearer $(tok $SA)" -H "X-User-Id: someone-else" $U/api/cover/health
code -H "Authorization: Bearer $(tok $SA)" -H "X_User_Id: someone-else" $U/api/cover/health
# what the service logged: the real sub, never the spoof
docker compose logs --tail 10 cover-svc | grep "user=" | grep -v "user=-"
docker compose logs --tail 10 cover-svc | grep -c "user=someone-else"
```

Expected: `200`, `200`, then two log lines like
`service=cover user=spoof-a-13570 path=/health status=200` (the `$RANDOM`
number will differ), and a final count of `0`. (The `grep -v "user=-"` hides
the compose healthcheck lines, which carry no user.)

Real run (test-key mode):

```text
200
200
cover-svc-1  | INFO cvtool.access: service=cover user=spoof-a-13570 path=/health status=200   (x2)
0
```

What Kong did: the Lua step deletes every spelling of `X-User-Id` before it
sets the header from the verified token's `sub`, so the service logs the real
user. The rate limiter counts the same value, so a spoof cannot buy a fresh
quota either: send a 4th request with a spoofed header and it is still a `429`.

## 5. Each /api path reaches a different container

```bash
T=$(tok alice)
for n in score rewrite cover; do curl -s -H "Authorization: Bearer $T" $U/api/$n/health; echo; done
docker compose logs --tail 3 score-svc rewrite-svc cover-svc
```

Expected: `{"service":"score"}`, `{"service":"rewrite"}`, `{"service":"cover"}`,
and each service's log shows one line like
`service=score user=alice path=/health status=200`. The path is `/health`, not
`/api/score/health`, because the routes use `strip_path: true`.

To watch live, in a second terminal:

```sh
docker compose logs -f score-svc rewrite-svc cover-svc
```

What Kong did: the route's `paths` (`/api/score`, `/api/rewrite`, `/api/cover`)
each point at a different Kong service, which forwards to `score-svc:8080`,
`rewrite-svc:8080` or `cover-svc:8080` on the internal Docker network.

## 6. Backends are unreachable except through Kong

```bash
# service port 8080 is not published -> 000 (connection refused)
code --max-time 3 http://localhost:8080
# Kong's admin API listens inside the container only -> 000
code --max-time 3 http://localhost:8001
# the only door is Kong
code -H "Authorization: Bearer $(tok alice)" $U/api/score/health
```

Expected: `000`, `000`, `200` (curl prints `000` when the connection is refused;
without `-w` it says "Connection refused").

What Kong did: nothing; this is compose. Only `kong` has a `ports:` entry, and
the services sit on a private network, so authentication cannot be skipped by
talking to a service directly.

## Bonus: body size and malformed headers

```bash
# 6 MB body -> 413 (request-size-limiting, after the token is checked)
head -c 6000000 /dev/zero | curl -s -o /dev/null -w '%{http_code}\n' -X POST --data-binary @- \
  -H "Authorization: Bearer $(tok alice)" $U/api/score/
# anything but exactly "Bearer <jwt>" -> 401
code -H "Authorization: Token $(tok alice)" $U/api/score/health
```

Expected: `413`, `401`.

## Clean up

```bash
docker compose down --remove-orphans
rm -rf $K
unset COMPOSE_FILE
```

`kong/kong.yml` is gitignored and now holds the test key. Re-render it with
your real `.env` before running against Supabase.

## Next steps

- Share rate-limit counters across Kong nodes: change `policy: local` to
  `policy: redis` and add a Redis container. The Oracle override already
  has one for `acme`.
- Move from a rendered file to Postgres-backed Kong managed with decK
  (the spec's "Approach 2"): Kong gets an Admin API and config changes
  apply without restarts.
