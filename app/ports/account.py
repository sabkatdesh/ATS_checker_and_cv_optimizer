"""A person's account: what they agreed to, whether it is being deleted, and their data."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from app.domain.terms import TERMS_VERSION


@dataclass(frozen=True)
class AccountRow:
    terms_version: str | None = None
    delete_after: datetime | None = None


@dataclass(frozen=True)
class ExportRow:
    id: str
    user_id: str
    path: str


class AccountRepo(Protocol):
    def get(self, user_id: str) -> AccountRow: ...

    def accept_terms(self, user_id: str, version: str, at: datetime) -> None: ...

    def set_deletion(self, user_id: str, delete_after: datetime | None) -> None: ...

    def due_for_deletion(self, now: datetime, limit: int) -> list[str]: ...

    def has_active_job(self, user_id: str) -> bool: ...

    def export_data(self, user_id: str) -> dict[str, list[dict[str, Any]]]:
        """Everything kept about this person, by table. `renders` is newest first."""
        ...

    def record_export(self, export: ExportRow, at: datetime) -> None: ...

    def exports_since(self, user_id: str, since: datetime) -> int: ...

    def old_exports(self, before: datetime, limit: int) -> list[ExportRow]: ...

    def delete_export(self, export_id: str) -> None: ...


def accepted(row: AccountRow) -> bool:
    return row.terms_version == TERMS_VERSION
