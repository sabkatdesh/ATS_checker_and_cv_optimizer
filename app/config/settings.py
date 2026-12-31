"""Typed application settings. Env names follow the runbook (ENV, API__CORS_ORIGINS, ...)."""

import json
import re
from typing import Annotated, Any, Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from pydantic_settings.exceptions import SettingsError

from app.config.credit_settings import LimitSettings, PaymentsSettings, PricingSettings
from app.config.db_settings import (
    AuthSettings,
    BonusSettings,
    DbSettings,
    DeletionSettings,
    StorageSettings,
)
from app.config.deploy_checks import deploy_problems
from app.config.llm_settings import LlmSettings
from app.config.ops_settings import LangfuseSettings, OpsSettings
from app.config.pipeline_settings import PipelineSettings
from app.config.queue_settings import QueueSettings, RedisSettings
from app.config.render_settings import RenderSettings

Env = Literal["dev", "test", "staging", "prod"]

_ORIGIN_RE = re.compile(r"^https?://[A-Za-z0-9.-]+(:\d{1,5})?$")
_LOCAL_HOSTS = ("localhost", "127.0.0.1")


class ConfigError(RuntimeError):
    """Invalid configuration. The message never contains input values."""


class ApiSettings(BaseModel):
    cors_origins: Annotated[list[str], NoDecode] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    # Proxies we run in front of the app. 0 = use the socket peer; N = the Nth X-Forwarded-For
    # entry from the right (the leftmost entries are client-controlled and never trusted).
    trusted_proxy_hops: int = Field(default=0, ge=0, le=10)
    # Optional single-IP header set by an edge we trust (e.g. CF-Connecting-IP); wins when set.
    client_ip_header: str | None = None

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_origins(cls, v: Any) -> Any:
        if isinstance(v, str):
            text = v.strip()
            if text.startswith("["):
                try:
                    v = json.loads(text)
                except ValueError:
                    raise ValueError("must be a JSON list or comma-separated origins") from None
            else:
                v = [p.strip() for p in text.split(",") if p.strip()]
        return v

    @field_validator("cors_origins")
    @classmethod
    def _check_origins(cls, v: list[str]) -> list[str]:
        for origin in v:
            if origin == "*":
                raise ValueError("use explicit origins, '*' is not allowed")
            if not _ORIGIN_RE.fullmatch(origin):
                raise ValueError("each origin must look like https://host[:port]")
        return v


class ObsSettings(BaseModel):
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "console"] = "json"
    release: str | None = None


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_nested_delimiter="__",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    env: Env = "dev"
    api: ApiSettings = Field(default_factory=ApiSettings)
    auth: AuthSettings = Field(default_factory=AuthSettings)
    obs: ObsSettings = Field(default_factory=ObsSettings)
    llm: LlmSettings = Field(default_factory=LlmSettings)
    pipeline: PipelineSettings = Field(default_factory=PipelineSettings)
    db: DbSettings = Field(default_factory=DbSettings)
    storage: StorageSettings = Field(default_factory=StorageSettings)
    render: RenderSettings = Field(default_factory=RenderSettings)
    bonus: BonusSettings = Field(
        default_factory=BonusSettings, validation_alias=AliasChoices("bonus", "guards")
    )
    deletion: DeletionSettings = Field(default_factory=DeletionSettings)
    pricing: PricingSettings = Field(default_factory=PricingSettings)
    limits: LimitSettings = Field(default_factory=LimitSettings)
    payments: PaymentsSettings = Field(default_factory=PaymentsSettings)
    redis: RedisSettings = Field(default_factory=RedisSettings)
    queue: QueueSettings = Field(default_factory=QueueSettings)
    sentry_dsn: SecretStr | None = None
    ops: OpsSettings = Field(default_factory=OpsSettings)
    langfuse: LangfuseSettings = Field(default_factory=LangfuseSettings)
    supabase_url_legacy: str | None = Field(default=None, validation_alias="SUPABASE_URL")
    supabase_secret_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("SUPABASE_SECRET_KEY", "SUPABASE_SERVICE_KEY"),
    )

    @model_validator(mode="after")
    def _no_localhost_in_deployed_envs(self) -> "AppSettings":
        if self.env in ("staging", "prod"):
            for origin in self.api.cors_origins:
                if any(host in origin for host in _LOCAL_HOSTS):
                    raise ValueError(
                        f"api.cors_origins: localhost origins are not allowed when env={self.env}"
                    )
        return self

    @model_validator(mode="after")
    def _redis_in_deployed_envs(self) -> "AppSettings":
        # Without Redis the API queues jobs in process, where no worker ever runs them.
        if self.env in ("staging", "prod") and self.redis.url is None:
            raise ValueError(f"redis.url: REDIS__URL is required when env={self.env}")
        return self

    @model_validator(mode="after")
    def _no_hs256_outside_dev(self) -> "AppSettings":
        if self.auth.hs256_secret is not None and self.env not in ("dev", "test"):
            raise ValueError(f"auth.hs256_secret: not allowed when env={self.env}")
        return self

    @property
    def supabase_url(self) -> str | None:
        return self.auth.supabase_url or self.supabase_url_legacy


def _format_errors(exc: ValidationError) -> str:
    lines = ["Invalid configuration:"]
    for err in exc.errors(include_input=False, include_url=False):
        field = ".".join(str(p) for p in err["loc"]) or "settings"
        lines.append(f"  - {field}: {err['msg']}")
    return "\n".join(lines)


def load_settings(**overrides: Any) -> AppSettings:
    try:
        settings = AppSettings(**overrides)
    except ValidationError as exc:
        raise ConfigError(_format_errors(exc)) from None
    except SettingsError:
        raise ConfigError("Invalid configuration: could not parse environment values") from None
    problems = deploy_problems(settings)
    if problems:
        raise ConfigError(
            "\n".join(["Unsafe deployment settings:", *(f"  - {p}" for p in problems)])
        )
    return settings
