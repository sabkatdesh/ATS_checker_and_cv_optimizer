"""The sessions this process is generating right now, from the first status check to the
settlement. The pipeline's run registry covers only the graph: while the PDFs are made a run
is still alive and must not be taken for one that a restart left behind.

In memory, so it assumes one API process (M6 moves runs to jobs).
"""

import threading
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager


class ActiveRuns:
    def __init__(self) -> None:
        self._runs: Counter[str] = Counter()
        self._lock = threading.Lock()

    @contextmanager
    def track(self, session_id: str) -> Iterator[None]:
        with self._lock:
            self._runs[session_id] += 1
        try:
            yield
        finally:
            with self._lock:
                self._runs[session_id] -= 1
                self._runs += Counter()  # drops the entries that reached zero

    def if_idle(self, session_id: str, action: Callable[[], bool]) -> bool | None:
        """action() with no run able to start meanwhile; None, without calling it, when the
        session has a run."""
        with self._lock:
            if self._runs[session_id]:
                return None
            return action()
