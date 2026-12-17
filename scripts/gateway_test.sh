#!/usr/bin/env bash
# Start Kong + services with a throwaway ES256 key pair and run the gateway tests.
set -euo pipefail

cd "$(dirname "$0")/.."

if docker compose version >/dev/null 2>&1; then
  COMPOSE=(docker compose)
else
  COMPOSE=(docker-compose)
fi
COMPOSE+=(-f docker-compose.yml -f docker-compose.test.yml)

tmp="$(mktemp -d)"
cleanup() {
  "${COMPOSE[@]}" down --remove-orphans >/dev/null 2>&1 || true
  rm -rf "$tmp"
}
trap cleanup EXIT

openssl ecparam -name prime256v1 -genkey -noout -out "$tmp/private.pem" 2>/dev/null
openssl ec -in "$tmp/private.pem" -pubout -out "$tmp/public.pem" 2>/dev/null
printf 'JWT_ISSUER=test-issuer\nJWT_PUBLIC_KEY_FILE=%s\n' "$tmp/public.pem" > "$tmp/env"

services/.venv/bin/python scripts/render_kong.py --env "$tmp/env" --out kong/kong.yml

"${COMPOSE[@]}" up -d --build --wait

GW_URL=http://localhost:8000 \
GW_PRIVATE_KEY="$tmp/private.pem" \
GW_PUBLIC_KEY="$tmp/public.pem" \
GW_ISS=test-issuer \
  services/.venv/bin/pytest -p no:asyncio tests/gateway -q "$@"
