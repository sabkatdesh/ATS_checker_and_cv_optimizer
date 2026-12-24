"""A JobRunner world: the real graph on a scripted LLM, memory repos, MemoryQueue, MemoryBus."""

import asyncio
import uuid

from app.adapters.llm.fake import DEFAULT_DIR
from app.config.settings import AppSettings
from app.container import Container
from app.domain.cv.rewrite import RewrittenCV
from app.domain.match.schemas import Eligibility
from app.domain.questions.schemas import GapQuestion, GapQuestions
from app.domain.trust.judge import JudgeFindings
from app.pipeline.checkpointer import MemoryCheckpointerFactory
from app.pipeline.graph import build_letter_graph, build_state_graph
from app.pipeline.runner import JobRunner
from app.pipeline.service import PipelineService
from app.ports.credits import NewSession
from app.ports.jobs import JobRow
from app.services.job_start import start_generation
from tests.fakes.backend import FakeBackend, fund
from tests.fakes.fake_auth import USER_A
from tests.fakes.fake_renderers import FakeCoverLetterRenderer, FakePdfRenderer
from tests.fakes.frozen_clock import FrozenClock
from tests.pipeline.helpers import deps_for, persona_cv, persona_jd_text, persona_profile, tech_jd
from tests.pipeline.scripted_gateway import Outcome

PRICE = 8


def draft() -> RewrittenCV:
    draft = RewrittenCV.model_validate_json((DEFAULT_DIR / "rewrite.json").read_text("utf-8"))
    return draft.model_copy(update={"meta": persona_cv().meta, "education": persona_cv().education})


def script(questions: bool = False, **extra: list[Outcome]) -> dict[str, list[Outcome]]:
    steps: dict[str, list[Outcome]] = {
        "jd_extract": [tech_jd()],
        "eligibility": [Eligibility(score=60, gaps=["Kubernetes"] if questions else [])],
        "rewrite": [draft(), draft()],
        "verify_claims": [JudgeFindings()],
    }
    if questions:
        steps["gap_questions"] = [
            GapQuestions(questions=[GapQuestion(id="q1", text="Kubernetes?")])
        ]
    return {**steps, **extra}


def world(steps: dict[str, list[Outcome]], clock=None) -> tuple[FakeBackend, Container]:
    FakePdfRenderer.calls.clear()
    FakePdfRenderer.raise_on_render = None
    backend = FakeBackend(clock=clock or FrozenClock())
    backend.master_profiles.upsert_default(USER_A, persona_profile())
    fund(backend, USER_A, 100)
    backend.gateway, deps = deps_for(steps)
    checkpoints = MemoryCheckpointerFactory()
    pipeline = PipelineService(
        build_state_graph(deps), deps.runs, checkpoints, build_letter_graph(deps)
    )
    c = Container(
        AppSettings(_env_file=None, env="test"),
        **backend.repos(),
        pipeline=pipeline,
        checkpointer=checkpoints,
        llm=backend.llm,
        pdf_factory=FakePdfRenderer,
        cover_letter_factory=FakeCoverLetterRenderer,
    )
    return backend, c


def start(c: Container) -> JobRow:
    sid = str(uuid.uuid4())
    new = NewSession(
        user_id=USER_A,
        session_id=sid,
        jd_text=persona_jd_text(),
        source_cv={},
        options={"cover_letter": False},
        template_id="classic",
        paid_tier="standard",
        price_credits=PRICE,
    )
    result = asyncio.run(start_generation(c, USER_A, new, PRICE, f"key-{sid}"))
    job = c.jobs.get_any(result.job_id)
    assert job is not None and job.status == "queued"
    return job


def run(c: Container, job: JobRow, task: str = "generate", seq: int | None = None) -> None:
    current = c.jobs.get_any(job.id)
    seq = seq if seq is not None else (current.enqueue_seq if current else 1)
    asyncio.run(JobRunner(c).run(job.id, task, seq))  # type: ignore[arg-type]


def events(backend: FakeBackend, job: JobRow):
    return backend.job_events.after(job.id, 0)
