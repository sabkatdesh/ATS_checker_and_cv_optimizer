"""Run the golden cases against the real model. Paid, by hand, never in CI.

    uv run python scripts/golden_eval.py                        # the estimate, no network
    uv run python scripts/golden_eval.py --yes --max-usd 2      # paid: the owner's yes

No call starts if the spend plus its worst case could pass --max-usd.
"""

from __future__ import annotations

import argparse
import os
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.adapters.llm._breaker import BreakerRegistry  # noqa: E402
from app.adapters.llm._pricing import PriceTable  # noqa: E402
from app.adapters.llm.registry import ProviderRegistry  # noqa: E402
from app.adapters.llm.router import LLMRouter  # noqa: E402
from app.adapters.usage.memory_sink import MemoryUsageSink  # noqa: E402
from app.config.llm_routes import RouteTable  # noqa: E402
from app.config.settings import load_settings  # noqa: E402
from app.container import Container  # noqa: E402
from app.pipeline.checkpointer import MemoryCheckpointerFactory  # noqa: E402
from app.pipeline.deps import PipelineDeps  # noqa: E402
from app.pipeline.graph import build_state_graph  # noqa: E402
from app.pipeline.prompts.loader import PromptLibrary  # noqa: E402
from app.pipeline.service import PipelineService  # noqa: E402
from app.pipeline.state import RunOptions  # noqa: E402
from app.pipeline.summary import ats_score_of  # noqa: E402
from app.ports.llm import LLMRequest, Usage  # noqa: E402
from evals.golden.score import GoldenCase, RunResult, failed, load_cases, score  # noqa: E402
from scripts._cost_gate import (  # noqa: E402
    BudgetedGateway,
    BudgetExceeded,
    est_input_tokens,
    worst_case_usd,
)
from scripts._cost_plan import STEPS  # noqa: E402

PER_CASE_USD = Decimal("0.15")  # measured in M3 and M9
MAX_CAP = Decimal("2.00")


def run_case(case: GoldenCase, gateway: Any, settings: Any) -> RunResult:
    deps = PipelineDeps(gateway=gateway, prompts=PromptLibrary(), settings=settings)
    svc = PipelineService(build_state_graph(deps), deps.runs, MemoryCheckpointerFactory())
    svc.run(
        job_description=case.job_description(),
        profile=case.profile(),
        thread_id=case.name,
        options=RunOptions(cover_letter=False),
    )
    if "await_answers" in svc.get_state(case.name)["next"]:
        svc.resume(case.name, case.answers())
    values = svc.get_state(case.name)["values"]
    return RunResult(
        values["source_cv"],
        values["tailored_cv"],
        ats_score_of(values.get("ats_before")),
        ats_score_of(values.get("ats")),
        values.get("answers"),
    )


def paid(cases: list[GoldenCase], cap: Decimal) -> int:
    settings = load_settings()
    sink = MemoryUsageSink()
    container = Container(settings, usage_sink=sink)
    full = container.validate_llm_config()
    prices = PriceTable.from_file(settings.llm.prices_file)
    table = RouteTable({s: full.resolve(s) for s in STEPS}, dict.fromkeys(STEPS), full.embeddings)
    providers = ProviderRegistry(settings, prices=prices, breakers=BreakerRegistry())

    def worst(req: LLMRequest[Any]) -> Decimal:
        route = table.resolve(req.step)
        return worst_case_usd(route, est_input_tokens(req), prices, provider=route.provider)

    def used(req: LLMRequest[Any], usage: Usage) -> Decimal:
        route = table.resolve(req.step)
        return prices.cost(route.provider, route.model, usage)

    gate = BudgetedGateway(LLMRouter(table, providers, container.usage), cap, worst, used)
    bad = 0
    for case in cases:
        try:
            names = failed(score(case, run_case(case, gate, settings.pipeline)))
        except BudgetExceeded:
            print(f"{case.name}: stopped, the next call could pass the cap")
            bad += 1
            break
        except Exception as exc:  # noqa: BLE001 - the type only, never message text
            print(f"{case.name}: failed to run, {type(exc).__name__}")
            bad += 1
            continue
        bad += bool(names)
        print(f"{case.name}: {'ok' if not names else 'FAIL ' + ', '.join(names)}")
    print(f"total spent ${gate.spent:.4f}")
    return 1 if bad else 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--max-usd", type=Decimal)
    args = parser.parse_args(argv)
    if os.environ.get("CI"):
        print("refused: the golden set costs money and never runs in CI", file=sys.stderr)
        return 2
    cases = load_cases()
    if not args.yes and args.max_usd is None:
        print(f"estimate ${PER_CASE_USD * len(cases):.2f} for {len(cases)} cases; nothing was run")
        return 0
    if not args.yes or args.max_usd is None or not 0 < args.max_usd <= MAX_CAP:
        print(f"refused: a paid run needs --yes and --max-usd up to {MAX_CAP}", file=sys.stderr)
        return 2
    return paid(cases, args.max_usd)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
