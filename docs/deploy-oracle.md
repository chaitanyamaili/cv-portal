# Deploying to Oracle Cloud Always Free

Status: files are ready, nothing has been deployed. These steps have not been
run end to end, so expect to adjust. Details that change (limits, regions)
are marked "check Oracle's current Always Free page".

## What you get, and the catches

- Target: one Ampere A1.Flex (arm64) VM running Ubuntu. As of late 2026 Always
  Free Ampere A1 is 2 OCPU / 12 GB total across your A1 instances (it was
  4 OCPU / 24 GB until June 2026). Check Oracle's current Always Free page.
  Every image here has an arm64 build, and `services/` builds natively on the VM.
- Capacity: in some regions A1 creation fails with "out of capacity". Retry
  later, try another availability domain, or pick another home region. The
  home region is fixed at signup.
- Idle reclaim: Oracle can reclaim Always Free A1 instances that stay idle
  for 7 days (CPU, network and memory all low; the memory threshold for A1 is
  below 20%). A mostly idle gateway can hit this. Options: accept it and
  re-create the VM; keep the VM busy; or convert the account to pay-as-you-go
  (Always Free resources stay free, and are not reclaimed that way). Check
  Oracle's current terms before relying on any of these.

## 1. Create the VM

1. Create a `VM.Standard.A1.Flex` instance, 2 OCPU / 12 GB or less, Ubuntu
   (aarch64) image, with your SSH public key.
2. Open ports in the VCN security list (Networking > VCN > Security Lists):
   add ingress rules from `0.0.0.0/0`, TCP, destination ports **80** and **443**.
   Do not open 8000. The Oracle override does not publish it.

## 2. Open the VM's own firewall

Oracle's Ubuntu images ship iptables rules that reject new inbound
connections, separate from the VCN list. Add 80 and 443 and save the rules:

```bash
sudo iptables -I INPUT 5 -p tcp --dport 80 -m state --state NEW -j ACCEPT
sudo iptables -I INPUT 5 -p tcp --dport 443 -m state --state NEW -j ACCEPT
sudo apt-get update && sudo apt-get install -y iptables-persistent
sudo netfilter-persistent save
```

(Docker's published ports are NAT-ed and sometimes work without this, but do
it anyway so the setup does not depend on that.)

## 3. Install Docker and get the code

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER     # log out and back in
git clone <your repo url> kong-api-gateway && cd kong-api-gateway
```

## 4. Free domain (DuckDNS)

Let's Encrypt needs a domain name. At duckdns.org sign in, create a subdomain
(for example `my-cv-tool.duckdns.org`) and set its IP to the VM's public IP.
Check it resolves before continuing:

```bash
dig +short my-cv-tool.duckdns.org
```

## 5. Configure

```bash
cp .env.example .env
```

Edit `.env`:

- `LLM_BACKEND` plus its key: `gemini` + `GEMINI_API_KEY` (free tier) or
  `anthropic` + `ANTHROPIC_API_KEY`; see [llm-backends.md](llm-backends.md)
- `JWT_ISSUER` and `JWT_PUBLIC_KEY_FILE` for your Supabase project; set up
  the project first (sign-ups off, ES256 key, issuer check, spend limit) per
  [supabase-setup.md](supabase-setup.md). Make the PEM after the venv in step 6
  exists: `~/cvtool-venv/bin/python scripts/jwks_to_pem.py <jwks_url> > kong/jwt_public.pem`
- `ACME_DOMAIN=my-cv-tool.duckdns.org`
- `ACME_EMAIL=you@example.com`

Create `web/config.js` from `web/config.example.js` with your Supabase URL and
publishable key. It is gitignored, so copy it onto the VM yourself. It needs no
domain: the page calls `/api/*` on its own origin.

## 6. Render the Kong config and start

The venv lives in your home directory (not `/tmp`, which is cleared on
reboot) and is reused for updates. `jinja2` renders the config; `pyjwt` and
`cryptography` are what `jwks_to_pem.py` imports.

```bash
python3 -m venv ~/cvtool-venv && ~/cvtool-venv/bin/pip install jinja2 pyjwt cryptography
~/cvtool-venv/bin/python scripts/jwks_to_pem.py https://<ref>.supabase.co/auth/v1/.well-known/jwks.json > kong/jwt_public.pem
~/cvtool-venv/bin/python scripts/render_kong.py --oracle
docker compose -f docker-compose.yml -f docker-compose.oracle.yml up -d --build --wait
```

`--oracle` adds the global `acme` plugin and fails if `ACME_DOMAIN` or
`ACME_EMAIL` is empty. The override publishes `80:8000` and `443:8443` on
Kong only (it replaces the base file's `8000:8000` with `!override`, so 8000
is not exposed; `!override` needs Docker Compose 2.24 or newer, so check
`docker compose version`), and adds a Redis container (named volume `redis-data`) where
the acme plugin stores its account and certificates, so they survive restarts.

## 7. Get the certificate

The acme plugin answers Let's Encrypt's HTTP-01 challenge on port 80, so port
80 must reach Kong from the internet (VCN list, VM iptables, DNS pointing at
the VM). The `/` web route matches every path, so the challenge request
reaches the global plugin.

Request the first certificate through Kong's Admin API. The `POST /acme`
endpoint requires `host=<your-domain>` (400 without it). The admin API
listens on 127.0.0.1 inside the kong container, and the `kong:3.9` image
has neither `curl` nor `wget`. Run a throwaway curl container in Kong's
network namespace:

```bash
KONG=$(docker compose -f docker-compose.yml -f docker-compose.oracle.yml ps -q kong)
docker run --rm --network container:$KONG curlimages/curl \
  -s -X POST http://127.0.0.1:8001/acme -d host=my-cv-tool.duckdns.org
curl -I https://my-cv-tool.duckdns.org/
```

Success is a 201 with "certificate for host ... is created". Without the
call, the plugin may also create the certificate on the first HTTPS request;
the explicit call just gives a clear error message if it fails. List stored
certificates with `GET /acme/certificates` on the same address.

If this fails, read `docker compose ... logs kong`. Let's Encrypt rate-limits
repeated failures, so confirm DNS and port 80 first. The endpoint behavior
was checked against the plugin source in the `kong:3.9` image; the full
issuance flow has not been run.

With `--oracle`, every route answers plain HTTP with a `308` redirect to
`https://`, so a token is never sent over port 80. The one exception is an
HTTP-only `acme-challenge` route on `/.well-known/acme-challenge`, which lets
Let's Encrypt reach the acme plugin for issuance and renewal. (Checked locally
with a self-signed cert: `http://` → 308, challenge path not redirected,
`https://` API needs a token.)

## 8. Supabase

In the Supabase dashboard, Authentication > URL Configuration, add
`https://my-cv-tool.duckdns.org` to the redirect URLs (the page sends
`emailRedirectTo: location.origin`). Public sign-ups and anonymous sign-ins
must stay off; see [supabase-setup.md](supabase-setup.md). Time 3 to 5 real
rewrites there as well.

## Updating

```bash
git pull
~/cvtool-venv/bin/python scripts/render_kong.py --oracle    # only if kong/ or .env changed
docker compose -f docker-compose.yml -f docker-compose.oracle.yml up -d --build --wait
```

## Reminders

- Supabase free projects pause after about a week of inactivity, and login
  fails until you resume the project in the dashboard. Check Supabase's
  current free-plan terms.
- Set a monthly spend limit in the Anthropic console. Kong's rate limits cap
  requests per user, but only the console limit caps your bill.
- Rate-limit counters are `policy: local` (per Kong process, reset on restart).
  That is fine for one VM.
