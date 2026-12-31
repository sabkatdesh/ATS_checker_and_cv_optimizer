import uuid
from dataclasses import dataclass, field
from typing import Any

from app.adapters.clock import SystemClock
from app.adapters.db.account_repo import MemoryAccountRepo
from app.adapters.progress.memory_bus import MemoryBus
from app.adapters.queue.memory_queue import MemoryQueue
from app.adapters.ratelimit.memory_limiter import MemoryLimiter
from app.container_credits import PaymentPorts
from app.container_jobs import JobPorts
from app.ports.auth import TokenVerifier
from app.ports.clock import Clock
from app.ports.credits import CreditOpsRepo, GenerationStartRepo, StartContext, TierUpgradeRepo
from app.ports.idempotency import IdempotencyStore
from app.ports.llm import LLMGateway
from app.ports.photos import PhotoRepo
from app.ports.pipeline import PipelineRunner
from app.ports.rendering import CoverLetterRenderer
from app.ports.repositories import (
    CreditReadRepo,
    GuardRepo,
    MasterProfileRepo,
    ProfileRepo,
    RenderRepo,
    SessionRepo,
    TemplateRepo,
)
from tests.fakes.fake_auth import TOKEN_A, FakeAuth
from tests.fakes.fake_blob_storage import FakeBlobStorage
from tests.fakes.fake_payment_provider import FakePaymentProvider
from tests.fakes.fake_pipeline import FakePipeline
from tests.fakes.fake_render_service import FakeRenderService
from tests.fakes.fake_renderers import FakeCoverLetterRenderer
from tests.fakes.memory_credit_ops import MemoryCreditOps
from tests.fakes.memory_generation_start import MemoryGenerationStart
from tests.fakes.memory_idempotency import MemoryIdempotencyStore
from tests.fakes.memory_jobs_repo import MemoryJobEventsRepo, MemoryJobsRepo
from tests.fakes.memory_letter_start import MemoryLetterStart
from tests.fakes.memory_payments import MemoryPaymentRepo
from tests.fakes.memory_repos import (
    MemoryCreditRepo,
    MemoryGuardRepo,
    MemoryMasterProfileRepo,
    MemoryPhotoRepo,
    MemoryProfileRepo,
    MemoryTemplateRepo,
)
from tests.fakes.memory_session_repos import MemoryRenderRepo, MemorySessionRepo
from tests.fakes.memory_tier_upgrade import MemoryTierUpgrade
from tests.pipeline.scripted_gateway import ScriptedGateway

# Type-conformance checks: drift between the fakes and the ports fails mypy.
_auth: TokenVerifier = FakeAuth()
_pipeline: PipelineRunner = FakePipeline()
_llm: LLMGateway = ScriptedGateway({})
_cover_letter: CoverLetterRenderer = FakeCoverLetterRenderer()
_profiles: ProfileRepo = MemoryProfileRepo()
_master: MasterProfileRepo = MemoryMasterProfileRepo()
_templates: TemplateRepo = MemoryTemplateRepo()
_photos: PhotoRepo = MemoryPhotoRepo()
_sessions: SessionRepo = MemorySessionRepo()
_renders: RenderRepo = MemoryRenderRepo()
_credits: CreditReadRepo = MemoryCreditRepo()
_credit_ops: CreditOpsRepo = MemoryCreditOps(MemoryCreditRepo())
_guards: GuardRepo = MemoryGuardRepo(MemoryProfileRepo(), MemoryCreditRepo())
_idempotency: IdempotencyStore = MemoryIdempotencyStore()
_generation_start: GenerationStartRepo = MemoryGenerationStart(
    MemorySessionRepo(), MemoryCreditOps(MemoryCreditRepo())
)
_tier_upgrades: TierUpgradeRepo = MemoryTierUpgrade(
    MemorySessionRepo(), MemoryCreditOps(MemoryCreditRepo())
)


def _seeded_templates() -> MemoryTemplateRepo:
    """The default template, as the seed migration leaves it."""
    repo = MemoryTemplateRepo()
    repo.rows = [{"id": "classic", "tier": "standard", "is_active": True}]
    return repo


@dataclass
class FakeBackend:
    auth: FakeAuth = field(default_factory=FakeAuth)
    pipeline: FakePipeline = field(default_factory=FakePipeline)
    llm: ScriptedGateway = field(default_factory=lambda: ScriptedGateway({}))
    storage: FakeBlobStorage = field(default_factory=FakeBlobStorage)
    profiles: MemoryProfileRepo = field(default_factory=MemoryProfileRepo)
    master_profiles: MemoryMasterProfileRepo = field(default_factory=MemoryMasterProfileRepo)
    templates: MemoryTemplateRepo = field(default_factory=_seeded_templates)
    photo_repo: MemoryPhotoRepo = field(default_factory=MemoryPhotoRepo)
    renders: MemoryRenderRepo = field(default_factory=MemoryRenderRepo)
    render_service: FakeRenderService = field(init=False)
    sessions: MemorySessionRepo = field(init=False)
    credits: MemoryCreditRepo = field(default_factory=MemoryCreditRepo)
    credit_ops: MemoryCreditOps = field(init=False)
    generation_start: MemoryGenerationStart = field(init=False)
    tier_upgrades: MemoryTierUpgrade = field(init=False)
    guards: MemoryGuardRepo = field(init=False)
    idempotency: MemoryIdempotencyStore = field(default_factory=MemoryIdempotencyStore)
    accounts: MemoryAccountRepo = field(default_factory=MemoryAccountRepo)
    payment_provider: FakePaymentProvider = field(default_factory=FakePaymentProvider)
    payment_repo: MemoryPaymentRepo = field(init=False)
    clock: Clock = field(default_factory=SystemClock)
    jobs: MemoryJobsRepo = field(default_factory=MemoryJobsRepo)
    job_events: MemoryJobEventsRepo = field(init=False)
    queue: MemoryQueue = field(init=False)

    def __post_init__(self) -> None:
        self.sessions = MemorySessionRepo(self.renders)
        self.render_service = FakeRenderService(self.renders, self.storage)
        self.guards = MemoryGuardRepo(self.profiles, self.credits)
        self.credit_ops = MemoryCreditOps(self.credits)
        self.generation_start = MemoryGenerationStart(self.sessions, self.credit_ops, self.jobs)
        self.generation_start.read_context = self._start_context
        self.jobs.is_held = self._is_held
        self.jobs.session_status = lambda sid: self.sessions.rows.get(sid, {}).get("status")
        self.job_events = MemoryJobEventsRepo(self.jobs, lambda: self.clock.now())
        self.queue = MemoryQueue(self.clock)
        self.tier_upgrades = MemoryTierUpgrade(self.sessions, self.credit_ops)
        self.payment_repo = MemoryPaymentRepo(self.credits, self.profiles)

    def _start_context(self, user_id: str) -> StartContext:
        return StartContext(
            profile=self.master_profiles.get_default(user_id),
            never_paid=self.profiles.never_paid(user_id),
            tiers={str(t["id"]): str(t["tier"]) for t in self.templates.list_active()},
            account=self.accounts.get(user_id),
        )

    def _is_held(self, reservation_id: str) -> bool:
        found = self.credit_ops.reservations.get(reservation_id)
        return found is not None and found.row.status == "held"

    def repos(self) -> dict[str, Any]:
        """Container keyword overrides for every fake persistence port."""
        return {
            "auth": self.auth,
            "storage": self.storage,
            "profiles": self.profiles,
            "master_profiles": self.master_profiles,
            "templates": self.templates,
            "photo_repo": self.photo_repo,
            "sessions": self.sessions,
            "renders": self.renders,
            "render_service": self.render_service,
            "credits": self.credits,
            "credit_ops": self.credit_ops,
            "generation_start": self.generation_start,
            "tier_upgrades": self.tier_upgrades,
            "guards": self.guards,
            "accounts": self.accounts,
            "idempotency": self.idempotency,
            "payments": PaymentPorts(self.payment_provider, self.payment_repo),
            "job_ports": JobPorts(
                queue=self.queue,
                jobs=self.jobs,
                job_events=self.job_events,
                bus=MemoryBus(self.clock),
                limiter=MemoryLimiter(self.clock),
                clock=self.clock,
                letter_start=MemoryLetterStart(self.credit_ops, self.jobs),
            ),
        }


def auth_header(token: str = TOKEN_A) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def start_headers(token: str = TOKEN_A) -> dict[str, str]:
    """Auth plus a fresh Idempotency-Key, which /sessions/start requires."""
    return {**auth_header(token), "Idempotency-Key": str(uuid.uuid4())}


def fund(backend: FakeBackend, user_id: str, amount: int = 100) -> None:
    backend.credits.grant(user_id, amount, "adjustment", f"seed:{uuid.uuid4()}")


def backend_with_session(user_id: str, session_id: str, jd_text: str = "jd") -> FakeBackend:
    """A FakeBackend holding one running session, as /sessions/start leaves it."""
    backend = FakeBackend()
    backend.sessions.create(
        user_id, session_id, jd_text=jd_text, source_cv={}, options={}, template_id="classic"
    )
    return backend


def legacy_status_of(sessions: SessionRepo, user_id: str, session_id: str) -> str | None:
    """The status string the API would return for this session."""
    from app.domain.sessions.status import legacy_status

    row = sessions.get(user_id, session_id)
    return legacy_status(row.status, row.awaiting_kind) if row else None
