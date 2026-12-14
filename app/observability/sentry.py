"""Optional Sentry: off without a DSN; events are scrubbed of bodies, headers and messages."""

from typing import Any

import sentry_sdk

from app.config.settings import AppSettings
from app.observability.redaction import REDACTED, mask_text, redact_value

_DROPPED_HEADERS = {"authorization", "cookie"}


def _is_dropped(header: str) -> bool:
    name = header.lower()
    return name in _DROPPED_HEADERS or "signature" in name  # webhook signatures


def scrub_event(event: dict[str, Any], hint: dict[str, Any]) -> dict[str, Any]:
    request = event.get("request")
    if isinstance(request, dict):
        for key in ("data", "cookies", "query_string"):
            request.pop(key, None)
        if isinstance(request.get("url"), str):
            request["url"] = mask_text(request["url"])
        if isinstance(request.get("env"), dict):
            request["env"] = redact_value("env", request["env"])
        headers = request.get("headers")
        if isinstance(headers, dict):
            request["headers"] = redact_value(
                "headers",
                {k: v for k, v in headers.items() if not _is_dropped(k)},
            )
    for exc in (event.get("exception") or {}).get("values", []):
        exc["value"] = REDACTED
        for frame in (exc.get("stacktrace") or {}).get("frames", []):
            frame.pop("vars", None)
    for key in ("message", "logentry", "contexts"):
        event.pop(key, None)
    if "breadcrumbs" in event:
        event["breadcrumbs"] = redact_value("breadcrumbs", event["breadcrumbs"])
    for key in ("tags", "user"):
        if key in event:
            event[key] = redact_value(key, event[key])
    if isinstance(event.get("transaction"), str):
        event["transaction"] = mask_text(event["transaction"])
    if "extra" in event:
        event["extra"] = redact_value("extra", event["extra"])
    return event


def init_sentry(settings: AppSettings) -> bool:
    if settings.sentry_dsn is None:
        return False
    sentry_sdk.init(
        dsn=settings.sentry_dsn.get_secret_value(),
        environment=settings.env,
        release=settings.obs.release,
        send_default_pii=False,
        include_local_variables=False,
        max_request_body_size="never",
        traces_sample_rate=0.0,
        before_send=scrub_event,  # type: ignore[arg-type]
    )
    return True
