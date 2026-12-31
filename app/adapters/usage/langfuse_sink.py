"""Sends each model call to Langfuse as one OpenTelemetry span: names and numbers, never text."""

import json
import secrets
from typing import Any

import httpx

from app.adapters.usage.background import BackgroundSink
from app.config.ops_settings import LangfuseSettings
from app.ports.usage import LlmCallRecord

PATH = "/api/public/otel/v1/traces"
TRIES = 2


def otlp_body(record: LlmCallRecord) -> dict[str, Any]:
    end = int(record.at.timestamp() * 1_000_000) * 1000
    usage = record.usage
    attrs = {
        "langfuse.observation.type": "generation",
        "langfuse.observation.model.name": record.model,
        "langfuse.observation.level": "ERROR" if record.status == "error" else "DEFAULT",
        "langfuse.observation.usage_details": json.dumps(
            {
                "input": usage.input_tokens,
                "output": usage.output_tokens,
                "cache_read_input_tokens": usage.cache_read_tokens,
                "cache_creation_input_tokens": usage.cache_write_tokens,
            }
        ),
        "langfuse.observation.cost_details": json.dumps({"total": float(record.cost_usd)}),
        "langfuse.observation.metadata.step": record.step,
        "langfuse.observation.metadata.provider": record.provider,
        "langfuse.observation.metadata.prompt": f"{record.prompt_id}@{record.prompt_version}",
        "langfuse.observation.metadata.status": record.status,
        "langfuse.observation.metadata.error": record.error_kind or "",
        "langfuse.session.id": record.session_id or "",
    }
    span = {
        "traceId": secrets.token_hex(16),
        "spanId": secrets.token_hex(8),
        "name": record.step,
        "kind": 1,
        "startTimeUnixNano": str(end - record.latency_ms * 1_000_000),
        "endTimeUnixNano": str(end),
        "attributes": [{"key": k, "value": {"stringValue": v}} for k, v in attrs.items()],
    }
    return {"resourceSpans": [{"scopeSpans": [{"scope": {"name": "cv"}, "spans": [span]}]}]}


class LangfuseSink(BackgroundSink):
    def __init__(self, settings: LangfuseSettings, http: httpx.Client | None = None) -> None:
        client = http or httpx.Client(timeout=5)
        url = (settings.host or "").rstrip("/") + PATH
        key = settings.secret_key.get_secret_value() if settings.secret_key else ""
        headers = {
            "Authorization": f"Bearer {key}",
            "langfuse-project-id": settings.project_id or "",
            "x-langfuse-ingestion-version": "4",
        }

        def deliver(record: LlmCallRecord) -> None:
            body = otlp_body(record)
            for attempt in range(1, TRIES + 1):
                try:
                    client.post(url, json=body, headers=headers).raise_for_status()
                    return
                except httpx.HTTPError:
                    if attempt == TRIES:
                        raise

        super().__init__(deliver, name="langfuse")
