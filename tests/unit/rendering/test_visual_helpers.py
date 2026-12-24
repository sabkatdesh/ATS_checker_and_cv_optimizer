"""The visual comparison itself: it must notice real changes and ignore anti-aliasing noise."""

from PIL import Image, ImageDraw

from scripts import update_visual_baselines  # noqa: F401  (importable on every platform)
from tests.visual._cases import MAX_DIFF_FRACTION, cases, differing_fraction


def page() -> Image.Image:
    img = Image.new("L", (827, 1169), 255)
    ImageDraw.Draw(img).text((100, 100), "Experience", fill=0)
    return img


def test_identical_pages_do_not_differ() -> None:
    assert differing_fraction(page(), page()) == 0


def test_antialiasing_noise_is_ignored() -> None:
    noisy = page()
    for x in range(0, 800, 7):
        noisy.putpixel((x, 500), 245)  # a 10/255 shade: below the tolerance
    assert differing_fraction(page(), noisy) == 0


def test_a_moved_block_is_noticed() -> None:
    moved = Image.new("L", (827, 1169), 255)
    ImageDraw.Draw(moved).rectangle((50, 300, 780, 420), fill=0)
    assert differing_fraction(page(), moved) > MAX_DIFF_FRACTION


def test_every_template_has_cases_with_a_bangla_and_a_long_token_persona() -> None:
    by_template: dict[str, set[str]] = {}
    for template_id, persona in cases():
        by_template.setdefault(template_id, set()).add(persona)
    assert len(by_template) == 12
    assert all({"torture", "govt-bn", "fresher-short"} <= p for p in by_template.values())


def test_update_script_refuses_to_run_off_linux(monkeypatch) -> None:
    monkeypatch.setattr("sys.platform", "win32")
    assert update_visual_baselines.main([]) == 1


def test_bench_summary_and_percentile() -> None:
    from scripts.bench_render import percentile, summary

    times = [0.1 * i for i in range(1, 11)]
    assert percentile(times, 0.95) == 1.0 and "p50=" in summary(times) and "n=10" in summary(times)
