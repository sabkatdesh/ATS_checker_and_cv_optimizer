from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from app.pipeline.hooks import NodeHooks
    from app.pipeline.state import PipelineState, RunOptions
    from app.pipeline.summary import SessionSummary
    from app.ports.llm import CancelToken

JsonDict = dict[str, Any]


class PipelineRunner(Protocol):
    def run(
        self,
        *,
        job_description: str,
        profile: Mapping[str, Any],
        thread_id: str,
        options: "RunOptions",
        hooks: "NodeHooks | None" = None,
    ) -> JsonDict: ...

    def get_state(self, thread_id: str) -> JsonDict: ...  # {"values", "next", "interrupt"}

    def resume(
        self,
        thread_id: str,
        reply: Mapping[str, Any] | str | None,
        *,
        hooks: "NodeHooks | None" = None,
    ) -> JsonDict: ...

    def resume_cover_letter(
        self, thread_id: str, tone: str, length: str, *, hooks: "NodeHooks | None" = None
    ) -> JsonDict: ...

    def summary(self, thread_id: str) -> "SessionSummary | None": ...

    def cancel(self, thread_id: str) -> bool: ...

    # Async entry points: the worker runs the graph on its own loop (never via run_sync).
    async def arun(
        self,
        *,
        job_description: str,
        profile: Mapping[str, Any],
        thread_id: str,
        options: "RunOptions",
        hooks: "NodeHooks | None" = None,
        cancel: "CancelToken | None" = None,
    ) -> JsonDict: ...

    async def aresume(
        self,
        thread_id: str,
        reply: Mapping[str, Any] | str | None,
        *,
        hooks: "NodeHooks | None" = None,
        cancel: "CancelToken | None" = None,
    ) -> JsonDict: ...

    async def aresume_cover_letter(
        self,
        thread_id: str,
        tone: str,
        length: str,
        *,
        hooks: "NodeHooks | None" = None,
        cancel: "CancelToken | None" = None,
    ) -> JsonDict: ...

    async def adecline_cover_letter(
        self,
        thread_id: str,
        *,
        hooks: "NodeHooks | None" = None,
        cancel: "CancelToken | None" = None,
    ) -> JsonDict:
        """Finish a run paused at the letter options without the letter."""
        ...

    async def aletter(
        self,
        run_id: str,
        state: "PipelineState",
        *,
        hooks: "NodeHooks | None" = None,
        cancel: "CancelToken | None" = None,
    ) -> JsonDict:
        """Write only a cover letter from a finished run's CV and job post."""
        ...

    async def acontinue(
        self,
        thread_id: str,
        *,
        hooks: "NodeHooks | None" = None,
        cancel: "CancelToken | None" = None,
    ) -> JsonDict:
        """Carry on from the thread's last checkpoint."""
        ...

    def has_checkpoint(self, thread_id: str) -> bool: ...
