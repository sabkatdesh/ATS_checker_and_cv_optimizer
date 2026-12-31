"""Running-cost and observability settings (env prefixes OPS__, LANGFUSE__)."""

from decimal import Decimal

from pydantic import BaseModel, SecretStr


class OpsSettings(BaseModel):
    daily_llm_usd: Decimal = Decimal(3)
    monthly_llm_usd: Decimal | None = Decimal(30)
    db_limit_mb: int = 500
    storage_limit_mb: int = 1000


class LangfuseSettings(BaseModel):
    host: str | None = None
    project_id: str | None = None
    secret_key: SecretStr | None = None
