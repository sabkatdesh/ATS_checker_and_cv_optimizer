"""The legal pages must not promise something the server does not do."""

import re
from pathlib import Path

from app.config.db_settings import DeletionSettings
from app.services import account_export, retention


def test_the_pages_promise_what_the_server_does() -> None:
    text = Path("frontend/src/features/legal/facts.ts").read_text("utf-8")
    facts = {name: int(value) for name, value in re.findall(r"(\w+): (\d+),", text)}
    assert facts["deletionDays"] == DeletionSettings().grace_days
    assert facts["inactivePdfDays"] == retention.INACTIVE_PDF_DAYS
    assert facts["costRecordMonths"] == retention.LLM_CALL_MONTHS
    assert facts["signupGuardDays"] == retention.SIGNUP_GUARD_DAYS
    assert facts["exportHours"] == retention.EXPORT_HOURS == account_export.LINK_TTL_S // 3600
