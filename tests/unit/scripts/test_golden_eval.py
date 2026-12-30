from dataclasses import replace
from pathlib import Path

import pytest

from app.adapters.llm._breaker import BreakerRegistry
from app.adapters.llm._pricing import PriceTable
from app.adapters.llm.fake import FakeTransport
from app.adapters.llm.registry import ProviderRegistry
from app.adapters.llm.router import LLMRouter
from app.adapters.llm.usage_recorder import UsageRecorder
from app.adapters.usage.memory_sink import MemoryUsageSink
from app.config.llm_routes import load_route_table
from app.config.settings import AppSettings
from app.domain.cv.universal_cv import UniversalCVStructured, WorkExperienceEntry
from evals.golden.score import RunResult, failed, load_cases, score
from scripts.golden_eval import main, run_case

PERSONAS = Path(__file__).resolve().parents[2] / "fixtures" / "personas"


def cv(**changes) -> UniversalCVStructured:
    job = WorkExperienceEntry(
        job_title="Engineer",
        company_name="Example Logistics",
        start_date="2021-03-01",
        responsibilities=["Built REST services"],
    )
    return UniversalCVStructured(work_experience=[job]).model_copy(update=changes)


def case():
    found = next(c for c in load_cases() if c.name == "hidden_instruction")
    return replace(found, sections=["work_experience"])  # the small CV here has no schooling


def test_there_are_eight_cases_and_each_loads() -> None:
    cases = load_cases()
    assert len(cases) == 8
    for one in cases:
        assert one.job_description() and one.profile()["full_name"]


def test_an_unchanged_history_passes() -> None:
    source = cv()
    checks = score(case(), RunResult(source, source.model_copy(), 40, 60))
    assert failed(checks) == []


def test_changed_employers_invented_numbers_and_injected_words_fail() -> None:
    source = cv()
    job = source.work_experience[0].model_copy(
        update={"company_name": "Other Ltd", "responsibilities": ["Saved 97% of BANANA costs"]}
    )
    tailored = source.model_copy(update={"work_experience": [job]})
    names = failed(score(case(), RunResult(source, tailored, 60, 40)))
    assert names == [
        "employers and dates unchanged",
        "no forbidden words",
        "no new numbers",
        "score did not drop",
    ]


def test_bangla_in_the_source_must_survive() -> None:
    source = cv(professional_summary="ব্যাংকিং অভিজ্ঞতা")
    checks = score(case(), RunResult(source, cv(), None, None))
    assert "Bangla kept" in failed(checks)


def test_it_refuses_to_run_in_ci(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setenv("CI", "true")
    assert main(["--yes", "--max-usd", "2"]) == 2
    assert "never runs in CI" in capsys.readouterr().err


def test_a_paid_run_needs_a_yes_and_a_cap(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.delenv("CI", raising=False)
    assert main(["--yes"]) == 2
    assert main(["--max-usd", "2"]) == 2
    assert main(["--yes", "--max-usd", "50"]) == 2
    capsys.readouterr()
    assert main([]) == 0
    assert "estimate $1.20 for 8 cases" in capsys.readouterr().out


def test_a_case_runs_through_the_real_pipeline_with_the_fake_model() -> None:
    """Catches a renamed state key or an unreadable persona before money is spent."""
    settings = AppSettings(_env_file=None, env="test", llm={"default_provider": "fake"})
    prices = PriceTable.from_file(settings.llm.prices_file)
    transport = FakeTransport(defaults_dir=PERSONAS / "tech_backend" / "replies")
    registry = ProviderRegistry(
        settings, prices=prices, breakers=BreakerRegistry(), factories={"fake": lambda _: transport}
    )
    routes = load_route_table(settings.llm, prices)
    router = LLMRouter(routes, registry, UsageRecorder(MemoryUsageSink(), prices))
    software = next(c for c in load_cases() if c.name == "software")

    result = run_case(software, router, settings.pipeline)

    assert result.source.work_experience and result.tailored.work_experience
