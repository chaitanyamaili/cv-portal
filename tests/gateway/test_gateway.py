"""End-to-end tests against Kong running in front of the services.

Run via scripts/gateway_test.sh, which starts the stack and sets:
GW_URL, GW_PRIVATE_KEY, GW_PUBLIC_KEY, GW_ISS.
"""

import base64
import hashlib
import hmac
import io
import json
import os
import time
import uuid

import httpx
import jwt
import pytest
from docx import Document

GW_URL = os.environ.get("GW_URL", "http://localhost:8000")
ISS = os.environ.get("GW_ISS", "test-issuer")
JD = {"job_description": "We need a Python engineer with API experience."}
API = ["score", "rewrite", "cover"]


def _read(env):
    path = os.environ.get(env)
    if not path:
        pytest.skip(f"{env} not set; run scripts/gateway_test.sh")
    with open(path, "rb") as f:
        return f.read()


def user(name):
    """Distinct sub per test run, so reruns against a live Kong don't share counters."""
    return f"{name}-{uuid.uuid4().hex[:8]}"


def token(sub, iss=ISS, exp_seconds=300, **extra):
    claims = {"iss": iss, "exp": int(time.time()) + exp_seconds, "role": "authenticated"}
    claims.update(extra)
    claims = {k: v for k, v in claims.items() if v is not None}
    if sub is not None:
        claims["sub"] = sub
    return jwt.encode(claims, _read("GW_PRIVATE_KEY"), algorithm="ES256")


def bearer(tok):
    return {"Authorization": f"Bearer {tok}"}


def get(path, headers=None, params=None):
    return httpx.get(f"{GW_URL}{path}", headers=headers, params=params, timeout=30)


def fresh_minute():
    """Kong's minute window is wall-clock aligned; avoid straddling a boundary."""
    if time.time() % 60 > 50:
        time.sleep(61 - time.time() % 60)


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def test_web_root_no_token():
    r = get("/")
    assert r.status_code == 200
    assert "CV tool" in r.text


@pytest.mark.parametrize("name", API)
def test_no_token_401(name):
    assert get(f"/api/{name}/health").status_code == 401


def test_expired_token_401():
    tok = token(user("expired"), exp_seconds=-60)
    assert get("/api/score/health", bearer(tok)).status_code == 401


def test_tampered_token_401():
    tok = token(user("tampered"))
    head, payload, sig = tok.split(".")
    i = len(sig) // 2
    sig = sig[:i] + ("A" if sig[i] != "A" else "B") + sig[i + 1 :]
    assert get("/api/score/health", bearer(f"{head}.{payload}.{sig}")).status_code == 401


def test_wrong_issuer_401():
    tok = token(user("wrong-iss"), iss="someone-else")
    assert get("/api/score/health", bearer(tok)).status_code == 401


def test_hs256_token_401():
    # Alg confusion: HMAC-sign with the public key bytes as the secret.
    # Built by hand because PyJWT refuses a PEM as an HMAC secret.
    head = b64url(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    claims = {"sub": user("hs256"), "iss": ISS, "exp": int(time.time()) + 300,
              "role": "authenticated"}
    body = b64url(json.dumps(claims).encode())
    signing_input = f"{head}.{body}".encode()
    sig = hmac.new(_read("GW_PUBLIC_KEY"), signing_input, hashlib.sha256).digest()
    tok = f"{head}.{body}.{b64url(sig)}"
    assert get("/api/score/health", bearer(tok)).status_code == 401


def test_token_in_query_param_rejected():
    tok = token(user("query"))
    assert get("/api/score/health", params={"jwt": tok}).status_code == 401


@pytest.mark.parametrize("name", API)
def test_routing(name):
    r = get(f"/api/{name}/health", bearer(token(user("route"))))
    assert r.status_code == 200
    assert r.json() == {"service": name}


def test_rewrite_per_user_minute_limit():
    fresh_minute()
    a, b = bearer(token(user("a"))), bearer(token(user("b")))
    for _ in range(3):
        assert get("/api/rewrite/health", a).status_code == 200
    r = get("/api/rewrite/health", a)
    assert r.status_code == 429
    assert "Retry-After" in r.headers
    assert get("/api/rewrite/health", b).status_code == 200


def test_spoofed_user_header_ignored():
    fresh_minute()
    c = bearer(token(user("c")))
    for _ in range(3):
        assert get("/api/cover/health", c).status_code == 200
    r = get("/api/cover/health", {**c, "X-User-Id": "someone-else"})
    assert r.status_code == 429


@pytest.mark.parametrize("name", ["X_User_Id", "X_User-Id", "X-User_Id"])
def test_underscore_spoof_ignored(name):
    # Kong enables underscores_in_headers, so these all fill $http_x_user_id.
    fresh_minute()
    u = bearer(token(user("u")))
    for _ in range(3):
        assert get("/api/rewrite/health", u).status_code == 200
    assert get("/api/rewrite/health", {**u, name: "other"}).status_code == 429


@pytest.mark.parametrize("prefix", ["xBearer", "Token Bearer"])
def test_malformed_bearer_with_underscore_spoof_rejected(prefix):
    # jwt's unanchored regex still finds the token in these; we must not let
    # them through without a per-user identity.
    tok = token(user("malformed"))
    for _ in range(6):
        headers = {"Authorization": f"{prefix} {tok}", "X_User_Id": uuid.uuid4().hex}
        assert get("/api/rewrite/health", headers).status_code == 401


def test_token_without_sub_401():
    assert get("/api/score/health", bearer(token(None))).status_code == 401


def test_anon_role_token_401():
    tok = token(user("anon"), role="anon")
    assert get("/api/score/health", bearer(tok)).status_code == 401


def test_token_without_role_401():
    assert get("/api/score/health", bearer(token(user("norole"), role=None))).status_code == 401


def test_anonymous_sign_in_token_401():
    tok = token(user("anonymous"), is_anonymous=True)
    assert get("/api/score/health", bearer(tok)).status_code == 401


def test_is_anonymous_false_still_ok():
    tok = token(user("notanon"), is_anonymous=False)
    assert get("/api/score/health", bearer(tok)).status_code == 200


def test_limits_are_per_route():
    fresh_minute()
    a = bearer(token(user("a")))
    for _ in range(3):
        assert get("/api/rewrite/health", a).status_code == 200
    assert get("/api/rewrite/health", a).status_code == 429
    assert get("/api/score/health", a).status_code == 200


def test_oversize_upload_413():
    files = {"cv": ("cv.docx", b"\0" * (6 * 1024 * 1024))}
    r = httpx.post(
        f"{GW_URL}/api/score",
        headers=bearer(token(user("big"))),
        files=files,
        data=JD,
        timeout=60,
    )
    assert r.status_code == 413


def test_full_post_through_kong():
    doc = Document()
    doc.add_paragraph("Jane Example - Senior Python Engineer")
    doc.add_paragraph("Ten years building backend services and APIs.")
    buf = io.BytesIO()
    doc.save(buf)
    r = httpx.post(
        f"{GW_URL}/api/score",
        headers=bearer(token(user("full"))),
        files={"cv": ("cv.docx", buf.getvalue())},
        data=JD,
        timeout=130,
    )
    assert r.status_code == 200
    assert "score" in r.json()
