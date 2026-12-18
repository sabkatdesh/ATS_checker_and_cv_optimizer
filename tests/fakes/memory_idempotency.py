"""In-memory IdempotencyStore. Bodies round-trip through JSON, as jsonb would."""

import json
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from app.adapters.db.errors import DbUnavailable
from app.ports.idempotency import BeginResult, InProgress, Mismatch, New, Replay
from app.ports.repositories import JsonDict


@dataclass
class _Row:
    route: str
    request_hash: str
    status_code: int | None = None
    body: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class MemoryIdempotencyStore:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], _Row] = {}
        self.fail_complete = False
        self.fail_release = False
        self._lock = threading.Lock()  # the primary key, for starts racing in threads

    def begin(self, user_id: str, key: str, route: str, request_hash: str) -> BeginResult:
        with self._lock:
            row = self.rows.get((user_id, key))
            if row is None:
                self.rows[(user_id, key)] = _Row(route, request_hash)
                return New()
        if (row.route, row.request_hash) != (route, request_hash):
            return Mismatch()
        if row.status_code is None or row.body is None:
            return InProgress()
        return Replay(row.status_code, json.loads(row.body))

    def complete(self, user_id: str, key: str, status_code: int, body: JsonDict) -> None:
        if self.fail_complete:
            raise DbUnavailable
        row = self.rows[(user_id, key)]
        row.status_code, row.body = status_code, json.dumps(body)

    def release(self, user_id: str, key: str) -> None:
        if self.fail_release:
            raise DbUnavailable
        self.rows.pop((user_id, key), None)

    def purge_older_than(self, hours: int) -> int:
        cutoff = datetime.now(UTC) - timedelta(hours=hours)
        old = [k for k, row in self.rows.items() if row.created_at < cutoff]
        for k in old:
            del self.rows[k]
        return len(old)

    def age(self, user_id: str, key: str, *, hours: int) -> None:
        """Test helper: backdate a row."""
        self.rows[(user_id, key)].created_at -= timedelta(hours=hours)
