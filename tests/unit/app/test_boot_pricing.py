"""A bad pricing file stops the app at boot, not at the first generation."""

import pytest

from app.config.settings import AppSettings, ConfigError
from app.container import Container
from app.main import create_app


def test_bad_pricing_file_fails_at_boot(tmp_path):
    path = tmp_path / "pricing.yaml"
    path.write_text("tiers: {}", encoding="utf-8")
    settings = AppSettings(_env_file=None, env="test", pricing={"file": path})

    with pytest.raises(ConfigError, match="Invalid pricing file pricing.yaml"):
        create_app(Container(settings))
