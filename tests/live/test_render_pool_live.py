"""Real WeasyPrint in the render pool's child processes."""

import time

from app.adapters.llm.fake import DEFAULT_DIR
from app.domain.cv.cover_letter import CoverLetterStructured
from app.rendering.pooled import PooledCoverLetterRenderer
from app.rendering.process_pool import RenderPool
from app.rendering.render_job import RenderJobInput, run_render_job
from app.rendering.view_model import build_view
from tests.integration.jobs.runner_world import draft


def test_a_cv_and_a_letter_through_the_pool(live) -> None:
    pool = RenderPool(max_workers=2, timeout_s=60, max_tasks_per_child=2)
    letter = CoverLetterStructured.model_validate_json(
        (DEFAULT_DIR / "cover_letter.json").read_text("utf-8")
    )
    try:
        began = time.monotonic()
        view = build_view(draft().model_dump(mode="json"), "en", None)
        job = RenderJobInput("classic", view, "en", "#1f4e79", None, watermark=False)
        cv_pdf = pool.render(run_render_job, job).pdf
        first_s = time.monotonic() - began
        letters = PooledCoverLetterRenderer(pool)
        letter_pdf = letters.render_to_pdf(letter, tone="formal", candidate_name="Jane Example")
        assert cv_pdf.startswith(b"%PDF") and len(cv_pdf) > 5_000
        assert letter_pdf.startswith(b"%PDF") and len(letter_pdf) > 2_000
        assert "Jane Example" in letters.to_plain_text(letter, "Jane Example")
        for _ in range(4):  # past max_tasks_per_child: the children are replaced meanwhile
            assert letters.render_to_pdf(letter).startswith(b"%PDF")
    finally:
        pool.close()
    print(f"first render, with the child's start: {first_s:.1f} s")  # noqa: T201
    assert first_s < 30
