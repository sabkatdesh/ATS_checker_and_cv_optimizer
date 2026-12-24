"""Time cache-miss renders (PDF + page images + thumbnail) in a warm pool child.

  uv run python scripts/bench_render.py [--n 40] [--warmup 5]

Prints `p50=.. p95=.. max=.. n=..` in seconds. The budget is p95 < 1.5 s and p50 < 0.8 s for a
two-page CV; measure on Linux (WSL Ubuntu or CI), where the numbers are the production ones.
"""

import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.rendering.photo import photo_data_uri, process_photo  # noqa: E402
from app.rendering.process_pool import RenderPool  # noqa: E402
from app.rendering.registry import load_registry  # noqa: E402
from app.rendering.render_job import RenderJobInput, run_render_job, warm_child  # noqa: E402

P95_BUDGET_S, P50_BUDGET_S = 1.5, 0.8


def measure(n: int = 40, warmup: int = 5) -> list[float]:
    view = json.loads((ROOT / "tests/fixtures/cv_view/tech-en.json").read_text(encoding="utf-8"))
    photo = photo_data_uri(process_photo((ROOT / "tests/fixtures/photos/a.png").read_bytes()).webp)
    manifests = list(load_registry().active())
    pool = RenderPool(max_workers=1, timeout_s=60, initializer=warm_child)
    times: list[float] = []
    try:
        for i in range(warmup + n):
            m = manifests[i % len(manifests)]
            accent = m.accent.palette[i % len(m.accent.palette)]  # a different input each time
            job = RenderJobInput(
                m.id, view, "en", accent, photo if m.photo != "none" else None, False
            )
            started = time.perf_counter()
            pool.render(run_render_job, job)
            if i >= warmup:
                times.append(time.perf_counter() - started)
    finally:
        pool.close()
    return times


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


def summary(times: list[float]) -> str:
    return (
        f"p50={statistics.median(times):.3f} p95={percentile(times, 0.95):.3f} "
        f"max={max(times):.3f} n={len(times)}"
    )


def main(argv: list[str]) -> int:
    n = int(argv[argv.index("--n") + 1]) if "--n" in argv else 40
    warmup = int(argv[argv.index("--warmup") + 1]) if "--warmup" in argv else 5
    times = measure(n, warmup)
    print(summary(times))
    return 0 if percentile(times, 0.95) < P95_BUDGET_S else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
