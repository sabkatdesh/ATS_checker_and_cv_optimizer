import logging

from app.adapters.usage.fanout import FanoutSink
from app.adapters.usage.memory_sink import MemoryUsageSink
from app.adapters.usage.pg_sink import PgUsageSink
from app.config.settings import AppSettings
from app.container import Container
from app.observability.logging import configure_logging

DSN = "postgresql://app_backend.x:y@db.invalid:5432/postgres"


def test_without_a_database_costs_stay_in_memory() -> None:
    c = Container(AppSettings(_env_file=None, env="test"))
    assert isinstance(c.usage_sink, MemoryUsageSink)
    c.close()


def test_with_a_database_costs_are_saved_and_no_pool_is_opened_at_boot() -> None:
    c = Container(AppSettings(_env_file=None, env="test", db={"dsn": DSN}))
    assert isinstance(c.usage_sink, PgUsageSink)
    assert c._pool is None
    c.close()


def test_langfuse_is_added_when_it_is_configured() -> None:
    langfuse = {"host": "https://lf.example", "project_id": "p", "secret_key": "sk-t"}
    c = Container(AppSettings(_env_file=None, env="test", db={"dsn": DSN}, langfuse=langfuse))
    assert isinstance(c.usage_sink, FanoutSink)
    c.close()


def test_http_client_urls_are_not_logged() -> None:
    configure_logging(AppSettings(_env_file=None).obs)
    assert logging.getLogger("httpx").level == logging.WARNING
