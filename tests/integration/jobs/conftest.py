import pytest


@pytest.fixture
def alerts(monkeypatch) -> list[tuple[str, str]]:
    """(name, level) of every Sentry event an alert would send."""
    sent: list[tuple[str, str]] = []

    def capture(name: str, *, tag: str = "alert", level: str = "error") -> None:
        sent.append((name, level))

    monkeypatch.setattr("app.observability.alerts.capture_alert", capture)
    return sent
