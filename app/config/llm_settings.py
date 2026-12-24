"""LLM settings nested under AppSettings.llm (env prefix LLM__)."""

from pathlib import Path

from pydantic import BaseModel

_CONFIG_DIR = Path(__file__).resolve().parent


class LlmSettings(BaseModel):
    routes_file: Path = _CONFIG_DIR / "llm_routes.yaml"
    prices_file: Path = _CONFIG_DIR / "llm_prices.yaml"
    default_provider: str | None = None
    default_model: str | None = None
    aws_region: str = "us-east-1"
    bedrock_read_timeout_s: float = 160
    # Fake provider only: seconds each call takes, by prompt id; "*" is every other call.
    fake_latency_s: dict[str, float] = {}
