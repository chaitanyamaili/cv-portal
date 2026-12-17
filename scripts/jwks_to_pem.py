"""Print the PEM public key for the first ES256 key in a JWKS.

Usage: jwks_to_pem.py <jwks_url>
"""

import json
import sys
import urllib.request

from cryptography.hazmat.primitives import serialization
from jwt.algorithms import ECAlgorithm


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    with urllib.request.urlopen(sys.argv[1], timeout=10) as resp:
        jwks = json.load(resp)
    for jwk in jwks.get("keys", []):
        if jwk.get("alg") == "ES256":
            key = ECAlgorithm.from_jwk(json.dumps(jwk))
            pem = key.public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            sys.stdout.write(pem.decode())
            return 0
    print("no ES256 key in JWKS", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
