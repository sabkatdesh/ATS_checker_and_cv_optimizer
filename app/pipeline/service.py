"""PipelineService: runs, inspects and resumes the compiled graph (implements PipelineRunner).

The async methods (`arun`, `aresume`, `aresume_cover_letter`, `acontinue`) run the graph on the
caller's event loop (the worker's); the sync ones wrap the same core in `run_sync` for callers
without a loop.
"""

import asyncio
from collections.abc import Mapping
from typing import Any

from langgraph.graph import StateGraph
from langgraph.types import Command

from app.adapters.llm._sync import run_sync
from app.pipeline.checkpointer import CheckpointerFactory
from app.pipeline.errors import ErrorCode, NotAwaitingInput, PipelineCancelled, PipelineStepFailed
from app.pipeline.hooks import NodeHooks, Stage
from app.pipeline.runs import RunRegistry
from app.pipeline.state import PipelineState, RunOptions
from app.pipeline.summary import SessionSummary, summarize
from app.ports.llm import CancelToken

JsonDict = dict[str, Any]
AWAIT_ANSWERS = "await_answers"


def _config(thread_id: str) -> Any:
    return {"configurable": {"thread_id": thread_id}}


def _initial(
    job_description: str, profile: Mapping[str, Any], thread_id: str, options: RunOptions
) -> PipelineState:
    return {
        "session_id": thread_id,
        "jd_text": job_description,
        "profile": dict(profile),
        "options": options,
        "passes": 0,
        "warnings": [],
    }


def _answers(reply: Mapping[str, Any] | str | None) -> Command[Any]:
    # langgraph ignores a None resume and misreads {} as a map of interrupt ids; both mean
    # "nothing to say", which the node turns into skipped answers.
    return Command(resume=reply or "")


class PipelineService:
    def __init__(
        self,
        builder: StateGraph,
        runs: RunRegistry,
        checkpoints: CheckpointerFactory,
        letter: StateGraph | None = None,
    ) -> None:
        """`runs` must be the registry the graph was built with (`deps.runs`).

        Each run compiles `builder` with its own saver from `checkpoints.open_async()`; state is
        read through one graph compiled with the shared `checkpoints.reader()`.
        """
        self._builder = builder
        self._checkpoints = checkpoints
        self._graph = builder.compile(checkpointer=checkpoints.reader())
        self._runs = runs
        self._letter = letter.compile() if letter is not None else None
        # A failed or cancelled node leaves no checkpoint write, so the outcome is kept here.
        self._failures: dict[str, ErrorCode] = {}
        self._cancelled: dict[str, Stage] = {}

    async def _ainvoke(
        self,
        payload: Any,
        thread_id: str,
        hooks: NodeHooks | None,
        cancel: CancelToken | None = None,
    ) -> JsonDict:
        """Run the graph on the current loop; the saver's connection lives and dies with it."""
        ctx = self._runs.open(thread_id, hooks, cancel)
        try:
            async with self._checkpoints.open_async() as saver:
                graph = self._builder.compile(checkpointer=saver)
                await graph.ainvoke(payload, _config(thread_id))
                snapshot = await graph.aget_state(_config(thread_id))
        except PipelineStepFailed as failure:
            self._failures[thread_id] = failure.code
            raise
        except PipelineCancelled as cancelled:
            self._cancelled[thread_id] = cancelled.stage
            raise
        finally:
            self._runs.close(ctx)
        self._failures.pop(thread_id, None)
        self._cancelled.pop(thread_id, None)
        return dict(snapshot.values)

    def _next(self, thread_id: str) -> tuple[str, ...]:
        return tuple(self._graph.get_state(_config(thread_id)).next)

    # -- async entry points (the worker) -------------------------------------------------------

    async def arun(
        self,
        *,
        job_description: str,
        profile: Mapping[str, Any],
        thread_id: str,
        options: RunOptions,
        hooks: NodeHooks | None = None,
        cancel: CancelToken | None = None,
    ) -> JsonDict:
        initial = _initial(job_description, profile, thread_id, options)
        return await self._ainvoke(initial, thread_id, hooks, cancel)

    async def aresume(
        self,
        thread_id: str,
        reply: Mapping[str, Any] | str | None,
        *,
        hooks: NodeHooks | None = None,
        cancel: CancelToken | None = None,
    ) -> JsonDict:
        if AWAIT_ANSWERS not in await asyncio.to_thread(self._next, thread_id):
            raise NotAwaitingInput
        return await self._ainvoke(_answers(reply), thread_id, hooks, cancel)

    async def aresume_cover_letter(
        self,
        thread_id: str,
        tone: str,
        length: str,
        *,
        hooks: NodeHooks | None = None,
        cancel: CancelToken | None = None,
    ) -> JsonDict:
        payload: Command[Any] = Command(resume={"tone": tone, "length": length})
        return await self._ainvoke(payload, thread_id, hooks, cancel)

    async def adecline_cover_letter(
        self, thread_id: str, *, hooks: NodeHooks | None = None, cancel: CancelToken | None = None
    ) -> JsonDict:
        """Finish a run paused at the letter options without the letter."""
        payload: Command[Any] = Command(resume={"decline": True})
        return await self._ainvoke(payload, thread_id, hooks, cancel)

    async def acontinue(
        self, thread_id: str, *, hooks: NodeHooks | None = None, cancel: CancelToken | None = None
    ) -> JsonDict:
        """Carry on from the last checkpoint (a job re-claimed after its worker died)."""
        return await self._ainvoke(None, thread_id, hooks, cancel)

    async def aletter(
        self,
        run_id: str,
        state: PipelineState,
        *,
        hooks: NodeHooks | None = None,
        cancel: CancelToken | None = None,
    ) -> JsonDict:
        """Run only the letter node; nothing is checkpointed."""
        if self._letter is None:
            raise RuntimeError("this pipeline was built without the letter graph")
        ctx = self._runs.open(run_id, hooks, cancel)
        try:
            return dict(await self._letter.ainvoke(state, _config(run_id)))
        finally:
            self._runs.close(ctx)

    def has_checkpoint(self, thread_id: str) -> bool:
        return bool(self._graph.get_state(_config(thread_id)).values)

    # -- sync entry points ---------------------------------------------------------------------

    def run(
        self,
        *,
        job_description: str,
        profile: Mapping[str, Any],
        thread_id: str,
        options: RunOptions,
        hooks: NodeHooks | None = None,
    ) -> JsonDict:
        """Start a fresh run; returns the state values (paused or finished)."""
        initial = _initial(job_description, profile, thread_id, options)
        return run_sync(self._ainvoke(initial, thread_id, hooks))

    def get_state(self, thread_id: str) -> JsonDict:
        snapshot = self._graph.get_state(_config(thread_id))
        interrupts = snapshot.interrupts
        return {
            "values": dict(snapshot.values),
            "next": list(snapshot.next),
            "interrupt": interrupts[0].value if interrupts else None,
        }

    def resume(
        self,
        thread_id: str,
        reply: Mapping[str, Any] | str | None,
        *,
        hooks: NodeHooks | None = None,
    ) -> JsonDict:
        """Answer the gap questions and run to the next pause or the end."""
        if AWAIT_ANSWERS not in self._next(thread_id):
            raise NotAwaitingInput
        return run_sync(self._ainvoke(_answers(reply), thread_id, hooks))

    def resume_cover_letter(
        self, thread_id: str, tone: str, length: str, *, hooks: NodeHooks | None = None
    ) -> JsonDict:
        payload: Command[Any] = Command(resume={"tone": tone, "length": length})
        return run_sync(self._ainvoke(payload, thread_id, hooks))

    def cancel(self, thread_id: str) -> bool:
        """Cancel a running or paused thread; False when there is nothing to cancel.

        A paused thread is marked, so its next resume stops before any node runs.
        """
        if self._runs.cancel(thread_id):
            return True
        if not self._graph.get_state(_config(thread_id)).next:
            return False
        self._runs.open(thread_id)
        return self._runs.cancel(thread_id)

    def summary(self, thread_id: str) -> SessionSummary | None:
        return summarize(
            self._graph.get_state(_config(thread_id)).values,
            self._failures.get(thread_id),
            self._cancelled.get(thread_id),
        )
