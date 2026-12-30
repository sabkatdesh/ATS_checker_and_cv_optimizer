import json
import threading
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.adapters.usage import background
from app.adapters.usage.background import BackgroundSink
from app.adapters.usage.fanout import FanoutSink
from app.adapters.usage.langfuse_sink import LangfuseSink, otlp_body
from app.adapters.usage.pg_sink import PgUsageSink
from app.config.ops_settings import LangfuseSettings
from app.ports.llm import Usage
from app.ports.usage import LlmCallRecord
from tests.fakes.recording_pool import RecordingPool

SESSION = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a03"


def record(**changes: Any) -> LlmCallRecord:
    values: dict[str, Any] = {
        "at": datetime(2026, 12, 31, 10, 0, tzinfo=UTC),
        "step": "rewrite",
        "prompt_id": "rewrite",
        "prompt_version": 3,
        "provider": "bedrock",
        "model": "m",
        "status": "ok",
        "error_kind": None,
        "usage": Usage(input_tokens=10, output_tokens=5),
        "cost_usd": Decimal("0.012"),
        "latency_ms": 1500,
        "attempts": 2,
        "repaired": True,
        "fallback_used": False,
        "session_id": SESSION,
    }
    return LlmCallRecord(**(values | changes))


def test_the_record_has_no_field_that_could_hold_cv_text() -> None:
    assert set(LlmCallRecord.model_fields) == {
        "at", "step", "prompt_id", "prompt_version", "provider", "model", "status",
        "error_kind", "usage", "cost_usd", "latency_ms", "attempts", "repaired",
        "fallback_used", "user_id", "session_id", "job_id",
    }  # fmt: skip


def test_write_returns_at_once_while_delivery_hangs_and_close_flushes() -> None:
    gate, seen = threading.Event(), []

    def deliver(rec: LlmCallRecord) -> None:
        gate.wait(5)
        seen.append(rec.step)

    sink = BackgroundSink(deliver, name="t")
    sink.write(record())
    sink.write(record(step="second"))
    assert seen == []
    gate.set()
    sink.close(5)
    assert seen == ["rewrite", "second"]


def test_a_full_queue_drops_and_alerts_once(monkeypatch: pytest.MonkeyPatch) -> None:
    alerts: list[str] = []
    monkeypatch.setattr(background, "alert_warning", lambda name, **_: alerts.append(name))
    gate = threading.Event()
    sink = BackgroundSink(lambda _r: gate.wait(5), name="t", maxsize=1)
    for _ in range(5):
        sink.write(record())
    assert alerts == ["usage.dropped"]
    gate.set()
    sink.close(5)


def test_a_failed_delivery_does_not_stop_the_next() -> None:
    seen: list[str] = []

    def deliver(rec: LlmCallRecord) -> None:
        if rec.step == "bad":
            raise RuntimeError("database down")
        seen.append(rec.step)

    sink = BackgroundSink(deliver, name="t")
    sink.write(record(step="bad"))
    sink.write(record(step="good"))
    sink.close(5)
    assert seen == ["good"]


def test_the_database_row_fills_the_user_from_the_session() -> None:
    pool = RecordingPool()
    sink = PgUsageSink(lambda: pool)  # type: ignore[arg-type,return-value]
    sink.write(record(status="cancelled"))
    sink.close(5)
    sql, params = pool.log[0]
    assert "from public.cv_sessions where id" in sql
    assert params["session_id"] == SESSION
    assert (params["status"], params["attempts"], params["cost_usd"]) == (
        "cancelled",
        2,
        Decimal("0.012"),
    )


def test_an_id_that_is_not_a_uuid_is_stored_as_empty() -> None:
    pool = RecordingPool()
    sink = PgUsageSink(lambda: pool)  # type: ignore[arg-type,return-value]
    sink.write(record(session_id="thread-1"))
    sink.close(5)
    assert pool.log[0][1]["session_id"] is None


def test_the_trace_carries_numbers_and_names_only() -> None:
    body = otlp_body(record(status="error", error_kind="timeout"))
    span = body["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
    attrs = {a["key"]: a["value"]["stringValue"] for a in span["attributes"]}
    assert attrs["langfuse.observation.type"] == "generation"
    assert attrs["langfuse.session.id"] == SESSION
    assert attrs["langfuse.observation.level"] == "ERROR"
    assert json.loads(attrs["langfuse.observation.usage_details"])["input"] == 10
    assert (len(span["traceId"]), len(span["spanId"])) == (32, 16)
    assert int(span["endTimeUnixNano"]) - int(span["startTimeUnixNano"]) == 1_500_000_000


def test_langfuse_is_sent_with_the_secret_key_and_one_retry() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(503 if len(seen) == 1 else 200)

    settings = LangfuseSettings(host="https://lf.example/", project_id="p1", secret_key="sk-t")
    sink = LangfuseSink(settings, httpx.Client(transport=httpx.MockTransport(handler)))
    sink.write(record())
    sink.close(5)
    assert len(seen) == 2
    assert str(seen[0].url) == "https://lf.example/api/public/otel/v1/traces"
    assert seen[0].headers["authorization"] == "Bearer sk-t"
    assert seen[0].headers["langfuse-project-id"] == "p1"


def test_one_failing_sink_does_not_affect_the_other() -> None:
    class Broken:
        def write(self, _r: LlmCallRecord) -> None:
            raise RuntimeError

        def close(self, _t: float) -> None:
            raise RuntimeError

    seen: list[str] = []
    good = BackgroundSink(lambda r: seen.append(r.step), name="t")
    both = FanoutSink([Broken(), good])
    both.write(record())
    both.close(5)
    assert seen == ["rewrite"]
