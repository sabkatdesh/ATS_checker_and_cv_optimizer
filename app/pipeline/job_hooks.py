"""Node hooks for a job's run: durable `stage` / `progress` events and the refund high-water.

Before a node runs, `jobs.refund_progress` is raised to what a cancel during it would keep
(`cancel_progress(node, "during", ...)`); after it, to what a cancel after it keeps. Any
finisher settles from that column, so no process needs the run's memory. The repo never lowers
it. A failing hook is logged and ignored by the graph (`_notify`), so a run never stops here.
"""

import asyncio

from app.container import Container
from app.domain.credits.refund_policy import When, cancel_progress
from app.domain.jobs.events import ProgressData, StageData
from app.pipeline.hooks import RENDER_PCT, ProgressEvent, ProgressMark, Stage
from app.services.job_events import emit


class EventHooks:
    def __init__(self, c: Container, job_id: str, *, letter: bool = True) -> None:
        self._letter = letter  # False: no letter was ordered, so that step is never announced
        self._c = c
        self._job_id = job_id
        self._stage: Stage | None = None
        self._mark = ProgressMark()
        self._shown = 0
        self._rewrites = 0  # rewrite passes this run has finished (the loop back to ats_score)

    async def before_node(self, event: ProgressEvent) -> None:
        await self._record(event, "during")

    async def after_node(self, event: ProgressEvent) -> None:
        if event.node == "rewrite":
            self._rewrites += 1
        await self._record(event, "after")

    async def _record(self, event: ProgressEvent, when: When) -> None:
        c, job_id = self._c, self._job_id
        progress = cancel_progress(event.node, when, self._rewrites)
        await asyncio.to_thread(
            c.jobs.set_progress, job_id, event.stage, progress, c.job_clock.now()
        )
        if event.stage == "cover_letter" and not self._letter:
            return
        await self._announce(event.stage, event.progress, event.node)

    async def render(self) -> None:
        """The PDF step, which runs after the graph."""
        c = self._c
        await asyncio.to_thread(
            c.jobs.set_progress, self._job_id, "render", "rewrite_started", c.job_clock.now()
        )
        await self._announce("render", RENDER_PCT, "render")

    async def _announce(self, stage: Stage, progress: int, node: str) -> None:
        c, job_id = self._c, self._job_id
        if stage != self._stage:
            self._stage = stage
            await emit(c, job_id, "stage", StageData(stage=stage, label_key=f"stage.{stage}"))
        pct = self._mark.advance(progress)
        if pct > self._shown:
            self._shown = pct
            data = ProgressData(stage=stage, pct=pct, message_key=f"progress.{node}")
            await emit(c, job_id, "progress", data)
