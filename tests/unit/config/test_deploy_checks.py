from typing import Any

import pytest

from app.config.deploy_checks import deploy_problems, worker_problems
from app.config.settings import AppSettings, ConfigError, load_settings
from tests.unit.config.deploy_env import DSN, deployed

BASE_API = {"cors_origins": ["https://app.example.com"], "client_ip_header": "X-Real-IP"}


def build(env: str = "prod", **changes: Any) -> AppSettings:
    return AppSettings(_env_file=None, **deployed(env, **changes))


@pytest.mark.parametrize("env", ["staging", "prod"])
def test_a_complete_deployment_has_no_problems(env: str) -> None:
    assert deploy_problems(build(env)) == []
    assert load_settings(_env_file=None, **deployed(env)).env == env


@pytest.mark.parametrize(
    ("changes", "name"),
    [
        ({"db": {}}, "DB__DSN"),
        ({"db": {"dsn": DSN.replace(":5432", ":6543")}}, "DB__DSN"),
        ({"db": {"dsn": DSN.replace("?sslmode=require", "")}}, "DB__DSN"),
        ({"db": {"dsn": DSN.replace("app_backend.abcd", "postgres.abcd")}}, "DB__DSN"),
        ({"auth": {}}, "AUTH__SUPABASE_URL"),
        ({"auth": {"supabase_url": "http://abcd.supabase.co"}}, "AUTH__SUPABASE_URL"),
        ({"SUPABASE_SECRET_KEY": None}, "SUPABASE_SECRET_KEY"),
        ({"api": BASE_API | {"cors_origins": ["http://app.example.com"]}}, "API__CORS_ORIGINS"),
        ({"api": {"cors_origins": ["https://app.example.com"]}}, "API__CLIENT_IP_HEADER"),
        ({"bonus": {}}, "BONUS__HASH_PEPPER"),
        ({"bonus": {"hash_pepper": "short"}}, "BONUS__HASH_PEPPER"),
        ({"obs": {}}, "OBS__RELEASE"),
        ({"queue": {"sse_cap_s": 841}}, "QUEUE__SSE_CAP_S"),
        ({"llm": {"default_provider": "fake"}}, "LLM__DEFAULT_PROVIDER"),
        ({"sentry_dsn": None}, "SENTRY_DSN"),
        ({"payments": {"provider": "stripe"}}, "PAYMENTS__PROVIDER"),
        ({"payments": {"buy_credits_live": True}}, "PAYMENTS__BUY_CREDITS_LIVE"),
    ],
)
def test_each_unsafe_setting_is_named(changes: dict[str, Any], name: str) -> None:
    problems = deploy_problems(build("prod", **changes))
    assert len(problems) == 1, problems
    assert problems[0].startswith(name)


def test_staging_must_use_the_fake_model() -> None:
    problems = deploy_problems(build("staging", llm={}))
    assert [p.split(":")[0] for p in problems] == ["LLM__DEFAULT_PROVIDER"]


def test_no_value_ever_appears_in_the_error() -> None:
    bad = deployed("prod", bonus={"hash_pepper": "short-marker"}, obs={})
    bad["db"] = {"dsn": DSN.replace(":5432", ":1111")}
    with pytest.raises(ConfigError) as e:
        load_settings(_env_file=None, **bad)
    for marker in ("dsn-marker", "secret-marker", "short-marker", "pooler.example.com"):
        assert marker not in str(e.value)


@pytest.mark.parametrize("env", ["dev", "test"])
def test_local_environments_are_not_checked(env: str) -> None:
    assert deploy_problems(AppSettings(_env_file=None, env=env)) == []


def test_a_production_worker_needs_aws_keys() -> None:
    s = build("prod")
    assert [p.split(":")[0] for p in worker_problems(s, {})] == [
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
    ]
    assert worker_problems(s, {"AWS_ACCESS_KEY_ID": "a", "AWS_SECRET_ACCESS_KEY": "b"}) == []
    assert worker_problems(build("staging"), {}) == []
