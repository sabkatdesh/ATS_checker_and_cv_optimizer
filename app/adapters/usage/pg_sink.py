"""Saves every model call to public.llm_calls."""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from psycopg_pool import ConnectionPool

from app.adapters.usage.background import BackgroundSink
from app.ports.usage import LlmCallRecord

_SQL = """
insert into public.llm_calls (
  user_id, session_id, job_id, step, provider, model, prompt_version,
  input_tokens, output_tokens, cache_read_tokens, cache_write_tokens,
  latency_ms, cost_usd, status, error_code, attempts, repaired, fallback_used, created_at)
values (
  (select user_id from public.profiles where user_id = coalesce(
     %(user_id)s::uuid,
     (select user_id from public.cv_sessions where id = %(session_id)s::uuid))),
  %(session_id)s::uuid, %(job_id)s::uuid, %(step)s, %(provider)s, %(model)s, %(prompt_version)s,
  %(input_tokens)s, %(output_tokens)s, %(cache_read_tokens)s, %(cache_write_tokens)s,
  %(latency_ms)s, %(cost_usd)s, %(status)s, %(error_code)s, %(attempts)s, %(repaired)s,
  %(fallback_used)s, %(at)s)
"""


def _uuid(value: str | None) -> str | None:
    try:
        return str(UUID(value)) if value else None
    except ValueError:
        return None


def _params(record: LlmCallRecord) -> dict[str, Any]:
    fields = record.model_dump(exclude={"usage", "error_kind", "prompt_id"})
    return (
        fields
        | record.usage.model_dump()
        | {
            "error_code": record.error_kind,
            "prompt_version": f"{record.prompt_id}@{record.prompt_version}",
            "user_id": _uuid(record.user_id),
            "session_id": _uuid(record.session_id),
            "job_id": _uuid(record.job_id),
        }
    )


class PgUsageSink(BackgroundSink):
    def __init__(self, pool: Callable[[], ConnectionPool]) -> None:
        def deliver(record: LlmCallRecord) -> None:
            with pool().connection() as conn:
                conn.execute(_SQL, _params(record))

        super().__init__(deliver, name="db")
