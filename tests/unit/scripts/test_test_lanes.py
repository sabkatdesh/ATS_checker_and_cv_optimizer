from pathlib import Path

from scripts.test_lanes import lanes

ROOT = Path(__file__).resolve().parents[3]


def _covers(entry: str, test_file: str) -> bool:
    return test_file == entry or test_file.startswith(entry + "/")


def test_every_test_file_is_in_exactly_one_lane():
    files = [p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").rglob("test_*.py")]
    plan = lanes()
    for test_file in files:
        owners = [n for n, entries in plan.items() if any(_covers(e, test_file) for e in entries)]
        assert len(owners) == 1, f"{test_file} is in {owners}"


def test_there_are_at_most_four_lanes_and_none_is_empty():
    plan = lanes()
    assert 1 < len(plan) <= 4
    assert all(plan.values())
