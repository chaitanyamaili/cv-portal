"""Render kong/kong.yml.j2 into a declarative Kong config.

Usage: render_kong.py [--env .env] [--out kong/kong.yml]
"""

import argparse
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

ROOT = Path(__file__).resolve().parent.parent
KONG_DIR = ROOT / "kong"

# Per-user limits; Kong OSS runs one rate-limiting instance per route.
APIS = [
    {"name": "score", "minute": 10, "day": 50},
    {"name": "rewrite", "minute": 3, "day": 20},
    {"name": "cover", "minute": 3, "day": 20},
]


def read_env(path: Path) -> dict[str, str]:
    env = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip().strip("'\"")
    return env


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", type=Path, default=ROOT / ".env")
    parser.add_argument("--out", type=Path, default=KONG_DIR / "kong.yml")
    args = parser.parse_args()

    env = read_env(args.env)
    issuer = env.get("JWT_ISSUER")
    key_file = env.get("JWT_PUBLIC_KEY_FILE")
    if not issuer or not key_file:
        parser.error(f"JWT_ISSUER and JWT_PUBLIC_KEY_FILE must be set in {args.env}")
    # A relative key path is relative to the env file's directory.
    pem = (args.env.resolve().parent / key_file).read_text().strip()

    jinja = Environment(
        loader=FileSystemLoader(KONG_DIR),
        undefined=StrictUndefined,
        keep_trailing_newline=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    rendered = jinja.get_template("kong.yml.j2").render(
        apis=APIS,
        jwt_issuer=issuer,
        public_key_pem=pem,
        user_id_lua=(KONG_DIR / "user_id.lua").read_text().strip(),
    )
    args.out.write_text(rendered)


if __name__ == "__main__":
    main()
