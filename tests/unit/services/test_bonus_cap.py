from datetime import UTC, datetime

from tests.fakes.memory_repos import MemoryCreditRepo, MemoryGuardRepo, MemoryProfileRepo


def test_over_the_daily_cap_the_bonus_waits_for_a_person() -> None:
    profiles, credits = MemoryProfileRepo(), MemoryCreditRepo()
    guards = MemoryGuardRepo(profiles, credits)
    outcomes = []
    for i in range(7):
        uid = f"u{i}"
        profiles.bonus[uid] = {"verified": datetime.now(UTC)}
        outcomes.append(
            guards.claim(uid, f"ip{i}", None, ip_max=3, device_max=1, amount=100, daily_max=5)
        )
    assert outcomes == ["granted"] * 5 + ["pending_review"] * 2
