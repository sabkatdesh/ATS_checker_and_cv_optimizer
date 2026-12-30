"""Names-only check of a .env file. It never prints a value, a length or a hash.

  uv run python scripts/check_env.py [--env-file .env]
  uv run python scripts/check_env.py --show-project-ref [--env-file .env]
  uv run python scripts/check_env.py --strict [--env-file .env]

The first form lists which names the app needs and does not find, which names it knows and
does not find, and which names in the file nothing reads any more. The second prints only the
Supabase project ref, the database host and the database role, so the owner can confirm which
project a run would touch without showing a secret.
"""

import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Names the app needs to run against the real services (dev). Every other setting has a default.
RUNTIME_NEEDED = {
    "AUTH__SUPABASE_URL": "app/config/db_settings.py (auth) and storage",
    "DB__DSN": "app/config/db_settings.py",
    "SUPABASE_SECRET_KEY": "app/config/settings.py (storage and admin calls)",
    "REDIS__URL": "app/config/queue_settings.py (jobs)",
}
# Read by scripts, tests or the frontend rather than by AppSettings.
EXTRAS = {
    "AWS_PROFILE": "boto3 credential chain",
    "AWS_REGION": "scripts/smoke_bedrock.py",
    "BEDROCK_SMOKE_MODEL": "scripts/smoke_bedrock.py",
    "M4_REMOTE": "tests/remote/_gate.py",
    "M4_PROJECT_REF": "tests/remote/_gate.py",
    "M6_LIVE": "tests/live/_env.py",
    "M6_LIVE_USER_A": "tests/live/_env.py",
    "M6_LIVE_USER_B": "tests/live/_env.py",
    "M6_ADMIN_DSN": "tests/live/_env.py",
    "M6_REDIS_URL": "tests/contract and the Arq spike",
    "RUN_INACTIVE_PROVIDERS": "tests/contract/llm/test_contract.py",
    "SUPABASE_PUBLISHABLE_KEY": "public key for scripts and the frontend",
    "SUPABASE_ANON_KEY": "public key (legacy name)",
    "SUPABASE_AUTH_GOOGLE_CLIENT_ID": "supabase/config.toml",
    "SUPABASE_AUTH_GOOGLE_SECRET": "supabase/config.toml",
    "SUPABASE_AUTH_CAPTCHA_SECRET": "supabase/config.toml",
    "SUPABASE_AUTH_SMTP_PASS": "supabase/config.toml",
}
_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")


def env_file_names(path: Path) -> set[str]:
    """Names assigned in the file, uppercased. Values are never read into a variable."""
    if not path.is_file():
        return set()
    names = set()
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = _LINE.match(line)
        if match and not line.lstrip().startswith("#"):
            names.add(match.group(1).upper())
    return names


def _walk(model: type, prefix: str, out: set[str]) -> None:
    for name, field in model.model_fields.items():  # type: ignore[attr-defined]
        full = f"{prefix}{name}".upper()
        alias = field.validation_alias
        choices = getattr(alias, "choices", None)
        aliases = [a.upper() for a in ([alias] if isinstance(alias, str) else list(choices or []))
                   if isinstance(a, str)]  # fmt: skip
        inner = field.annotation
        if isinstance(inner, type) and hasattr(inner, "model_fields"):
            # A sub-model can be reached by its own name or by an alias (bonus / guards).
            for head in {full, *(f"{prefix}{a}" for a in aliases)}:
                _walk(inner, f"{head}__", out)
        else:
            out.add(full)
            out.update(aliases)


def settings_names() -> set[str]:
    from app.config.settings import AppSettings

    out: set[str] = set()
    _walk(AppSettings, "", out)
    return out


def adapter_names() -> set[str]:
    from app.adapters.llm.anthropic_api import AnthropicSettings
    from app.adapters.llm.azure_openai import AzureSettings
    from app.adapters.llm.gemini import GeminiSettings
    from app.adapters.llm.ollama import OllamaSettings
    from app.adapters.llm.openai_api import OpenAISettings

    out: set[str] = set()
    for cls in (AnthropicSettings, AzureSettings, GeminiSettings, OllamaSettings, OpenAISettings):
        prefix = cls.model_config["env_prefix"].upper()
        out |= {f"{prefix}{f.upper()}" for f in cls.model_fields}
    return out


def known_names() -> set[str]:
    return settings_names() | adapter_names() | set(EXTRAS) | set(RUNTIME_NEEDED)


def invalid_names(path: Path) -> list[str]:
    """Names of settings that fail validation. The error text can echo a value, so only the
    location is used."""
    from pydantic import ValidationError

    from app.config.settings import AppSettings

    try:
        AppSettings(_env_file=str(path) if path.is_file() else None)
    except ValidationError as exc:
        return sorted({"__".join(str(p) for p in e["loc"]).upper() for e in exc.errors()})
    return []


def report(path: Path, environ: dict[str, str] | None = None) -> str:
    environ = dict(os.environ) if environ is None else environ
    in_file = env_file_names(path)
    present = in_file | {k.upper() for k in environ}
    known = known_names()
    lines = [f"file: {path.name} ({'found' if path.is_file() else 'NOT FOUND'})"]
    missing = sorted(n for n in RUNTIME_NEEDED if n not in present)
    lines.append("REQUIRED, MISSING: " + (", ".join(missing) or "none"))
    lines.append(f"KNOWN, PRESENT: {len(known & in_file)}")
    lines.append("INVALID: " + (", ".join(invalid_names(path)) or "none"))
    unset = sorted(n for n in known - in_file if n not in RUNTIME_NEEDED)
    lines.append("OPTIONAL, NOT SET: " + ", ".join(unset))
    obsolete = sorted(n for n in in_file if n not in known and not n.startswith("VITE_"))
    lines.append("UNKNOWN/OBSOLETE: " + (", ".join(obsolete) or "none"))
    return "\n".join(lines)


def _first(path: Path, names: tuple[str, ...], environ: dict[str, str]) -> str | None:
    """The value of the first name found. Used only to take apart a URL; never printed whole."""
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", line)
            if m and m.group(1).upper() in names and not line.lstrip().startswith("#"):
                return m.group(2).split(" #")[0].strip().strip("'\"")
    for name in names:
        if environ.get(name):
            return environ[name]
    return None


def project_ref_report(path: Path, environ: dict[str, str] | None = None) -> str:
    """Project ref, database host and database role: nothing else from either URL."""
    environ = dict(os.environ) if environ is None else {k.upper(): v for k, v in environ.items()}
    url = _first(path, ("AUTH__SUPABASE_URL", "SUPABASE_URL"), environ)
    dsn = _first(path, ("DB__DSN",), environ)
    host = urlsplit(url).hostname if url else None
    ref = host.split(".")[0] if host and host.endswith(".supabase.co") else None
    parts = urlsplit(dsn) if dsn else None
    db_host = parts.hostname if parts else None
    role = (parts.username or "").split(".")[0] if parts and parts.username else None
    return (
        f"supabase_url_ref={ref or 'unknown'}  db_dsn_host={db_host or 'unknown'}  "
        f"db_dsn_user_role={role or 'unknown'}"
    )


def strict_problems(path: Path) -> list[str]:
    """What a deployed process would refuse to start with. Names and rules only."""
    from app.config.deploy_checks import deploy_problems, worker_problems
    from app.config.settings import AppSettings

    bad = invalid_names(path)
    if bad:
        return [f"{name}: invalid" for name in bad]
    settings = AppSettings(_env_file=str(path) if path.is_file() else None)
    environ = dict(os.environ) | {name: "set" for name in env_file_names(path)}
    return deploy_problems(settings) + worker_problems(settings, environ)


def main(argv: list[str]) -> int:
    path = Path(argv[argv.index("--env-file") + 1]) if "--env-file" in argv else ROOT / ".env"
    if "--strict" in argv:
        problems = strict_problems(path)
        print("\n".join(problems) or "no problems")  # noqa: T201
        return 1 if problems else 0
    print(project_ref_report(path) if "--show-project-ref" in argv else report(path))  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
