"""Mint a JWT for exercising Kong locally.

Usage: mint_token.py --key <pem> --iss <iss> --sub <sub> [--alg ES256|HS256] [--exp-seconds N] [--role ROLE]

ES256 signs with the private key PEM. HS256 uses the file's bytes as the HMAC
secret: pass the *public* key to demonstrate that Kong refuses alg confusion.
"""

import argparse
import base64
import hashlib
import hmac
import json
import time
from pathlib import Path

import jwt


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def hs256(claims: dict, secret: bytes) -> str:
    # PyJWT refuses a PEM as an HMAC secret, so sign by hand.
    head = b64url(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = b64url(json.dumps(claims).encode())
    sig = hmac.new(secret, f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{b64url(sig)}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--iss", required=True)
    parser.add_argument("--sub", required=True)
    parser.add_argument("--alg", choices=["ES256", "HS256"], default="ES256")
    parser.add_argument("--exp-seconds", type=int, default=3600)
    parser.add_argument("--role", default="authenticated",
                        help='"role" claim; Kong only accepts "authenticated" (default)')
    args = parser.parse_args()

    key = args.key.read_bytes()
    claims = {"sub": args.sub, "iss": args.iss, "exp": int(time.time()) + args.exp_seconds,
              "role": args.role}
    if args.alg == "HS256":
        print(hs256(claims, key))
    else:
        print(jwt.encode(claims, key, algorithm="ES256"))


if __name__ == "__main__":
    main()
