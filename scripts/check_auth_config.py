"""Exits 1 unless a Supabase project confirms email addresses and offers Google sign-in.

    uv run python scripts/check_auth_config.py <project url> <publishable key>

Both arguments are public values. It only reads.
"""

import sys
from typing import Any

import httpx


def read_settings(
    url: str, publishable_key: str, *, transport: httpx.BaseTransport | None = None
) -> dict[str, Any]:
    with httpx.Client(timeout=10, transport=transport) as client:
        response = client.get(
            f"{url.rstrip('/')}/auth/v1/settings", headers={"apikey": publishable_key}
        )
        response.raise_for_status()
        return response.json()


def problems(settings: dict[str, Any]) -> list[str]:
    found = []
    if settings.get("mailer_autoconfirm", True):
        found.append("email confirmation is off")
    if not settings.get("external", {}).get("google"):
        found.append("Google sign-in is off")
    return found


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    settings = read_settings(*argv)
    found = problems(settings)
    for problem in found:
        print(f"FAIL {problem}")
    print(f"new sign-ups are {'off' if settings.get('disable_signup') else 'ON'}")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
