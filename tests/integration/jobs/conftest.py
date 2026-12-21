from io import StringIO
from types import SimpleNamespace

import pytest

from tests.fakes.fake_renderers import FakePdfRenderer
from tests.fakes.sentry_capture import captured_sentry
from tests.integration.jobs.privacy_world import Leaks


@pytest.fixture
def alerts(monkeypatch) -> list[tuple[str, str]]:
    """(name, level) of every Sentry event an alert would send."""
    sent: list[tuple[str, str]] = []

    def capture(name: str, *, tag: str = "alert", level: str = "error") -> None:
        sent.append((name, level))

    monkeypatch.setattr("app.observability.alerts.capture_alert", capture)
    return sent


@pytest.fixture
def leaks(monkeypatch, capfd):
    """The app's real logging and Sentry setup (create_app installs both). Its log goes to
    memory; whatever else is printed is caught from the process's own stdout and stderr."""
    log = StringIO()
    # Not sys.stderr itself: pytest puts its own back between this fixture and the test.
    monkeypatch.setattr("app.observability.logging.sys", SimpleNamespace(stderr=log))
    with captured_sentry(monkeypatch) as (settings, sent):
        assert settings.sentry_dsn is not None
        yield Leaks(log, sent, settings.sentry_dsn, lambda: "".join(capfd.readouterr()))
    FakePdfRenderer.raise_on_render = None
