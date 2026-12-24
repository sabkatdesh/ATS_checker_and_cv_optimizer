"""Base for the settings an inactive provider adapter reads for itself.

Only Bedrock's settings live in `AppSettings`. Every other adapter declares its own class
(`LLM__<NAME>__*` variables), read when that provider is first built, never at boot. A
deployment that does not select the provider never reads them.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


def env_config(prefix: str) -> SettingsConfigDict:
    return SettingsConfigDict(
        env_prefix=prefix,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )


class AdapterEnv(BaseSettings):
    """Subclasses set `model_config = env_config("LLM__<NAME>__")`."""
