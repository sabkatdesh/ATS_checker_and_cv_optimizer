from decimal import Decimal

import pytest

from app.config.settings import AppSettings


def test_ops_defaults_match_the_owner_budget() -> None:
    ops = AppSettings(_env_file=None).ops
    assert (ops.daily_llm_usd, ops.monthly_llm_usd) == (Decimal(3), Decimal(30))
    assert (ops.db_limit_mb, ops.storage_limit_mb) == (500, 1000)


def test_ops_and_langfuse_read_their_env_prefixes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPS__DAILY_LLM_USD", "1.5")
    monkeypatch.setenv("LANGFUSE__HOST", "https://cloud.langfuse.example")
    monkeypatch.setenv("LANGFUSE__SECRET_KEY", "lf-marker")
    s = AppSettings(_env_file=None)
    assert s.ops.daily_llm_usd == Decimal("1.5")
    assert s.langfuse.host == "https://cloud.langfuse.example"
    assert "lf-marker" not in repr(s)
