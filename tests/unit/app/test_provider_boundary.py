"""Bedrock is the only provider the app is configured for; the rest stay behind adapters.

Swapping a provider means a routes file, environment variables and (for a new one) one file in
`app/adapters/llm/`. These tests keep provider names, SDKs and URLs out of everything else.
"""

import ast
import re
from pathlib import Path

from app.config.settings import AppSettings

APP = Path(__file__).resolve().parents[3] / "app"
SDKS = {
    "boto3", "botocore", "aioboto3", "openai", "anthropic", "google.genai",
    "google.generativeai", "ollama", "mistralai", "cohere",
}  # fmt: skip
PROVIDER_WORDS = re.compile(r"azure|openai|anthropic|gemini|ollama", re.I)
PROVIDER_URLS = re.compile(
    r"amazonaws\.com|api\.openai\.com|openai\.azure\.com|api\.anthropic\.com"
    r"|generativelanguage\.googleapis\.com|:11434"
)
# The provider-specific modules; shared plumbing (router, stack, _sync, ports) is fine to import.
CONCRETE = tuple(
    f"app.adapters.{pkg}.{mod}"
    for pkg, mods in {
        "llm": [
            "bedrock_converse",
            "openai_api",
            "azure_openai",
            "anthropic_api",
            "gemini",
            "ollama",
        ],
        "embeddings": ["bedrock_titan"],
    }.items()
    for mod in mods
)
# Adapters and config may name providers; the boundary is everything else.
ALLOWED = ("adapters", "config")


def _py_files() -> list[Path]:
    return [p for p in APP.rglob("*.py") if "__pycache__" not in p.parts]


def _outside_allowed(path: Path) -> bool:
    return path.relative_to(APP).parts[0] not in ALLOWED


def _imports(path: Path) -> list[str]:
    names: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.append(node.module)
    return names


def test_app_settings_has_no_provider_fields() -> None:
    def walk(model: type, prefix: str = "") -> list[str]:
        found: list[str] = []
        for name, field in model.model_fields.items():  # type: ignore[attr-defined]
            found.append(prefix + name)
            inner = field.annotation
            if isinstance(inner, type) and hasattr(inner, "model_fields"):
                found += walk(inner, f"{prefix}{name}.")
        return found

    bad = [n for n in walk(AppSettings) if PROVIDER_WORDS.search(n)]
    assert bad == []


def test_provider_sdks_are_imported_only_by_adapters_and_config() -> None:
    offenders = [
        f"{p.relative_to(APP)}: {name}"
        for p in _py_files()
        if _outside_allowed(p)
        for name in _imports(p)
        if any(name == sdk or name.startswith(sdk + ".") for sdk in SDKS)
    ]
    assert offenders == []


def test_core_layers_never_import_a_concrete_provider_adapter() -> None:
    core = ("pipeline", "api", "services", "domain")
    offenders = [
        f"{p.relative_to(APP)}: {name}"
        for p in _py_files()
        if p.relative_to(APP).parts[0] in core
        for name in _imports(p)
        if name.startswith(CONCRETE)
    ]
    assert offenders == []


def test_provider_urls_live_only_in_adapters_and_config() -> None:
    offenders = [
        str(p.relative_to(APP))
        for p in _py_files()
        if _outside_allowed(p) and PROVIDER_URLS.search(p.read_text(encoding="utf-8"))
    ]
    assert offenders == []
