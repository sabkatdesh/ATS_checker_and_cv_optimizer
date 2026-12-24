from collections.abc import Mapping
from typing import Any

from app.pipeline.hooks import NodeHooks
from app.pipeline.state import RunOptions
from app.pipeline.summary import SessionSummary
from app.ports.llm import CancelToken


class FakePipeline:
    def __init__(self):
        self.next_nodes: list[str] = []
        self.values: dict = {}
        self.result: dict = {}
        self.summary_value: SessionSummary | None = None
        self.summary_error: Exception | None = None
        self.error: Exception | None = None
        self.calls: list[tuple[str, tuple, dict]] = []
        self.cancel_result = False
        # Checkpoints: threads paused at a node (seeded) and threads a run or resume has touched.
        self.paused: dict[str, list[str]] = {}
        self.threads: set[str] = set()

    def _enter(self, name, args, kwargs):
        self.calls.append((name, args, kwargs))
        if self.error is not None:
            raise self.error

    def run(
        self,
        *,
        job_description: str,
        profile: Mapping[str, Any],
        thread_id: str,
        options: RunOptions,
        hooks: NodeHooks | None = None,
    ) -> dict:
        kwargs = {
            "job_description": job_description,
            "profile": profile,
            "thread_id": thread_id,
            "options": options,
        }
        self._enter("run", (), kwargs)
        self.threads.add(thread_id)
        return self.result

    async def aletter(
        self, run_id: str, state: Any, *, hooks: Any = None, cancel: Any = None
    ) -> dict:
        self._enter("aletter", (run_id,), {"state": state})
        return self.result

    def get_state(self, thread_id: str) -> dict:
        self._enter("get_state", (thread_id,), {})
        waiting = self.paused.get(thread_id, self.next_nodes)
        return {"values": self.values, "next": waiting, "interrupt": None}

    def resume(
        self,
        thread_id: str,
        reply: Mapping[str, Any] | str | None,
        *,
        hooks: NodeHooks | None = None,
    ) -> dict:
        self._enter("resume", (thread_id, reply), {})
        self._resumed(thread_id)
        return self.result

    def resume_cover_letter(
        self, thread_id: str, tone: str, length: str, *, hooks: NodeHooks | None = None
    ) -> dict:
        self._enter("resume_cover_letter", (thread_id, tone, length), {})
        self._resumed(thread_id)
        return self.result

    def _resumed(self, thread_id: str) -> None:
        """Past the seeded pause: from now on the state is what the test scripted next."""
        self.paused.pop(thread_id, None)
        self.threads.add(thread_id)

    def summary(self, thread_id: str) -> SessionSummary | None:
        self.calls.append(("summary", (thread_id,), {}))
        if self.summary_error is not None:
            raise self.summary_error
        return self.summary_value

    def cancel(self, thread_id: str) -> bool:
        self.calls.append(("cancel", (thread_id,), {}))
        return self.cancel_result

    async def arun(
        self,
        *,
        job_description: str,
        profile: Mapping[str, Any],
        thread_id: str,
        options: RunOptions,
        hooks: NodeHooks | None = None,
        cancel: CancelToken | None = None,
    ) -> dict:
        return self.run(
            job_description=job_description, profile=profile, thread_id=thread_id, options=options
        )

    async def aresume(
        self,
        thread_id: str,
        reply: Mapping[str, Any] | str | None,
        *,
        hooks: NodeHooks | None = None,
        cancel: CancelToken | None = None,
    ) -> dict:
        return self.resume(thread_id, reply)

    async def aresume_cover_letter(
        self,
        thread_id: str,
        tone: str,
        length: str,
        *,
        hooks: NodeHooks | None = None,
        cancel: CancelToken | None = None,
    ) -> dict:
        return self.resume_cover_letter(thread_id, tone, length)

    async def adecline_cover_letter(
        self, thread_id: str, *, hooks: NodeHooks | None = None, cancel: CancelToken | None = None
    ) -> dict:
        self._enter("decline_cover_letter", (thread_id,), {})
        self._resumed(thread_id)
        return self.result

    async def acontinue(
        self, thread_id: str, *, hooks: NodeHooks | None = None, cancel: CancelToken | None = None
    ) -> dict:
        self._enter("acontinue", (thread_id,), {})
        return self.result

    def has_checkpoint(self, thread_id: str) -> bool:
        return thread_id in self.paused or thread_id in self.threads
