"""Moving a step to another provider is configuration only (routes file + env), no code."""

import asyncio
import json
from decimal import Decimal
from pathlib import Path

import httpx
import yaml

from app.adapters.llm._breaker import BreakerRegistry
from app.adapters.llm._pricing import PriceTable
from app.adapters.llm._retry import RetryPolicy
from app.adapters.llm.openai_api import build_openai_transport
from app.adapters.llm.registry import ProviderRegistry
from app.adapters.llm.router import LLMRouter
from app.adapters.llm.usage_recorder import UsageRecorder
from app.config.llm_routes import load_route_table
from app.config.llm_settings import LlmSettings
from app.config.settings import AppSettings
from app.ports.llm import CallMeta, LLMRequest, Message

REAL = Path(__file__).resolve().parents[2] / "app" / "config"


class Sink:
    def __init__(self) -> None:
        self.records: list[object] = []

    def write(self, record: object) -> None:
        self.records.append(record)


async def _instant(_delay: float) -> None:
    return None


def test_a_step_moves_to_an_openai_compatible_server_by_config_only(tmp_path, monkeypatch):
    routes = yaml.safe_load((REAL / "llm_routes.yaml").read_text(encoding="utf-8"))
    routes["defaults"] = {
        "provider": "openai",
        "model": "qwen2.5-7b-instruct",
        "timeout_s": 30,
        "max_retries": 1,
        "structured_mode": "prompt",
    }
    routes["embeddings"]["provider"] = "fake"
    routes["embeddings"]["model"] = "fake-1"
    (tmp_path / "routes.yaml").write_text(yaml.safe_dump(routes), encoding="utf-8")
    prices = yaml.safe_load((REAL / "llm_prices.yaml").read_text(encoding="utf-8"))
    prices["openai"] = {"qwen2.5-7b-instruct": {"input_per_m": "0.10", "output_per_m": "0.20"}}
    (tmp_path / "prices.yaml").write_text(yaml.safe_dump(prices), encoding="utf-8")

    monkeypatch.setenv("LLM__OPENAI__BASE_URL", "http://vllm.local/v1")
    monkeypatch.setenv("LLM__OPENAI__API_KEY", "local-key")
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = {
            "choices": [
                {"message": {"role": "assistant", "content": "done"}, "finish_reason": "stop"}
            ],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3},
        }
        return httpx.Response(200, json=body)

    def openai_over_mock(settings: AppSettings):
        transport = build_openai_transport(settings)  # reads LLM__OPENAI__* itself
        transport._transport = httpx.MockTransport(answer)
        return transport

    settings = AppSettings(
        _env_file=None,
        llm=LlmSettings(routes_file=tmp_path / "routes.yaml", prices_file=tmp_path / "prices.yaml"),
    )
    price_table = PriceTable.from_file(settings.llm.prices_file)
    table = load_route_table(settings.llm, price_table)
    registry = ProviderRegistry(
        settings,
        prices=price_table,
        breakers=BreakerRegistry(),
        retry=RetryPolicy(sleep=_instant, rand=lambda: 0.0),
        factories={"openai": openai_over_mock},
    )
    router = LLMRouter(table, registry, UsageRecorder(Sink(), price_table))
    request = LLMRequest(
        step="jd_extract",
        messages=[Message(role="user", content="hello")],
        metadata=CallMeta(prompt_id="jd.extract", user_id="u1"),
    )

    result = asyncio.run(router.complete(request))

    assert (result.provider, result.model, result.output) == (
        "openai",
        "qwen2.5-7b-instruct",
        "done",
    )
    assert str(seen[0].url) == "http://vllm.local/v1/chat/completions"
    assert seen[0].headers["authorization"] == "Bearer local-key"
    assert json.loads(seen[0].content)["model"] == "qwen2.5-7b-instruct"
    # 12 in x $0.10/M + 3 out x $0.20/M = $0.0000018, recorded to six places
    assert result.cost_usd == Decimal("0.000002")
