"""At most a few open progress streams per person (counted in this process: one API replica)."""

from collections import Counter
from collections.abc import AsyncIterator, Callable

MAX_STREAMS = 4


class TooManyStreams(Exception):
    pass


class StreamSlots:
    def __init__(self) -> None:
        self._open: Counter[str] = Counter()

    def take(self, user_id: str) -> Callable[[], None]:
        """Returns the release, which is safe to call twice."""
        if self._open[user_id] >= MAX_STREAMS:
            raise TooManyStreams
        self._open[user_id] += 1
        held = [True]

        def release() -> None:
            if held:
                held.clear()
                self._open[user_id] -= 1

        return release


async def releasing(stream: AsyncIterator[str], release: Callable[[], None]) -> AsyncIterator[str]:
    try:
        async for chunk in stream:
            yield chunk
    finally:
        release()
