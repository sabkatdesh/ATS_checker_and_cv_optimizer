import pytest

from app.config.settings import AppSettings, ConfigError
from app.workers import worker as worker_mod
from tests.unit.config.deploy_env import deployed


def test_a_prod_worker_without_aws_keys_does_not_start(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.delenv(name, raising=False)
    settings = AppSettings(_env_file=None, **deployed("prod"))
    monkeypatch.setattr(worker_mod, "load_settings", lambda: settings)
    monkeypatch.setattr(worker_mod, "keep_running", lambda _run: pytest.fail("worker started"))
    with pytest.raises(ConfigError, match="AWS_ACCESS_KEY_ID"):
        worker_mod.main()
