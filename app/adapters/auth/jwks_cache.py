import threading
from collections.abc import Callable
from typing import Any

import jwt

from app.ports.auth import AuthUnavailable, InvalidToken

_NO_KEYS = "Signing keys are unavailable"
_INVALID = "Invalid token"


class JwksCache:
    """Holds the provider's public keys; refetches on TTL expiry or one unknown kid at a time.

    With keys cached nobody waits for a refetch. Without any (just started), callers wait up to
    `cold_wait_s` for the fetch in flight; then, or at once when it failed, AuthUnavailable."""

    def __init__(
        self,
        url: str,
        ttl_s: int,
        fetch: Callable[[str], dict[str, Any]],
        clock: Callable[[], float],
        min_refetch_s: float = 30,
        cold_wait_s: float = 3,
    ) -> None:
        self._url = url
        self._ttl_s = ttl_s
        self._fetch = fetch
        self._clock = clock
        self._min_refetch_s = min_refetch_s
        self._cold_wait_s = cold_wait_s
        self._keys: dict[str, jwt.PyJWK] = {}
        self._fetched_at: float | None = None
        self._last_attempt: float | None = None
        self._in_flight = False
        self._lock = threading.Lock()
        self._idle = threading.Condition(self._lock)  # notified when a fetch has ended

    def key_for(self, kid: str) -> jwt.PyJWK:
        with self._lock:
            now = self._clock()
            expired = self._fetched_at is None or now - self._fetched_at >= self._ttl_s
            wanted = expired or kid not in self._keys
            cold = not self._keys
            may_fetch = (
                wanted
                and not self._in_flight
                and (self._last_attempt is None or now - self._last_attempt >= self._min_refetch_s)
            )
            if may_fetch:
                self._in_flight = True
                self._last_attempt = now
            elif cold:
                self._idle.wait_for(lambda: not self._in_flight, timeout=self._cold_wait_s)
                if not self._keys:
                    raise AuthUnavailable(_NO_KEYS)
        if may_fetch:
            self._refresh(now)
        with self._lock:
            key = self._keys.get(kid)
        if key is None:
            raise InvalidToken(_INVALID)
        return key

    def _refresh(self, now: float) -> None:
        """Network call runs without the lock; concurrent callers use what is cached."""
        keys: dict[str, jwt.PyJWK] | None = None
        try:
            keys = self._parse(self._fetch(self._url))
        except Exception:
            keys = None
        finally:
            # Even a BaseException (interrupt, cancel) must free the slot for the next attempt.
            with self._lock:
                self._in_flight = False
                if keys is not None:
                    self._keys = keys
                    self._fetched_at = now
                cold = not self._keys
                self._idle.notify_all()
        if cold:
            raise AuthUnavailable(_NO_KEYS) from None
        # otherwise keep serving the stale keys until the next allowed attempt

    @staticmethod
    def _parse(document: dict[str, Any]) -> dict[str, jwt.PyJWK]:
        keys: dict[str, jwt.PyJWK] = {}
        for entry in document.get("keys", []):
            try:
                if not isinstance(entry, dict) or not entry.get("kid"):
                    continue
                if entry.get("kty") == "oct" or entry.get("use", "sig") != "sig":
                    continue
                keys[str(entry["kid"])] = jwt.PyJWK(entry)
            except Exception:  # noqa: S112 - skip one bad entry, keep the rest
                continue
        if not keys:
            raise ValueError("no usable keys")
        return keys
