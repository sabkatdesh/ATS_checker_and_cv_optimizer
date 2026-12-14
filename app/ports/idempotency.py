"""Idempotency-Key store: one row per (user, key), in progress until a response is stored."""

from dataclasses import dataclass
from typing import Protocol

from app.ports.repositories import JsonDict


@dataclass(frozen=True)
class New:
    """The key was free and is now held by this request."""


@dataclass(frozen=True)
class Replay:
    status_code: int
    body: JsonDict


@dataclass(frozen=True)
class Mismatch:
    """The key was already used for another route or request body."""


@dataclass(frozen=True)
class InProgress:
    """The first request with this key has not stored its response."""


BeginResult = New | Replay | Mismatch | InProgress


class IdempotencyStore(Protocol):
    def begin(self, user_id: str, key: str, route: str, request_hash: str) -> BeginResult: ...

    def complete(self, user_id: str, key: str, status_code: int, body: JsonDict) -> None: ...

    def release(self, user_id: str, key: str) -> None: ...

    def purge_older_than(self, hours: int) -> int: ...
