import pytest

from tests.contract.ports_env import check_scratch_url


@pytest.mark.parametrize(
    "url",
    [
        "redis://127.0.0.1:6380/3",
        "redis://127.0.0.1:6380",
        "redis://127.0.0.1:6380/15?db=3",
        "redis://127.0.0.1:6380/3?db=15",
    ],
)
def test_guard_refuses_non_scratch_urls(url: str) -> None:
    with pytest.raises(ValueError):
        check_scratch_url(url)


def test_guard_accepts_scratch_url() -> None:
    check_scratch_url("redis://127.0.0.1:6380/15")
