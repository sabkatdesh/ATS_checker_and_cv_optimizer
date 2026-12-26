"""A real model rewrites a short bullet into a long one: it is still the same bullet."""

from app.domain.review.pairing import pair_items


def test_short_bullets_pair_with_their_long_rewrites() -> None:
    source = ["Built REST services", "Maintained the database schema"]
    rewritten = [
        "Designed and maintained REST APIs powering core logistics services in Python and FastAPI",
        "Maintained and evolved the PostgreSQL database schema to support changing business "
        "requirements",
        "Ran two internal services on a small Kubernetes cluster for one year, managing "
        "deployments and uptime",
    ]

    assert pair_items(source, rewritten) == {0: 0, 1: 1}


def test_a_plural_does_not_break_the_pair() -> None:
    source = ["Cared for ventilated patients", "Administered medication"]
    rewritten = [
        "Cared for ventilated and critically ill patients in the ICU, maintaining agreed "
        "standards of care on every shift.",
        "Performed comprehensive patient assessments and monitored clinical status.",
        "Administered medications accurately and maintained clear, complete written clinical "
        "records.",
    ]

    assert pair_items(source, rewritten) == {0: 0, 2: 1}


def test_one_shared_word_is_not_a_pair() -> None:
    assert pair_items(["Managed stock"], ["Managed a team of twelve nurses on night shifts"]) == {}


def test_bangla_bullets_pair_when_expanded() -> None:
    source = ["ঋণ প্রস্তাব যাচাই"]
    rewritten = ["ক্ষুদ্র ও মাঝারি ব্যবসার ঋণ প্রস্তাব যাচাই করে ঝুঁকি মূল্যায়ন প্রতিবেদন তৈরি"]

    assert pair_items(source, rewritten) == {0: 0}
