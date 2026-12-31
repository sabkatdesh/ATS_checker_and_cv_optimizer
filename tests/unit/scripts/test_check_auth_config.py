import httpx

from scripts.check_auth_config import problems, read_settings

GOOD = {"mailer_autoconfirm": False, "disable_signup": True, "external": {"google": True}}


def test_a_correct_project_has_no_problems() -> None:
    assert problems(GOOD) == []


def test_unconfirmed_email_and_missing_google_are_named() -> None:
    found = problems({"mailer_autoconfirm": True, "external": {"google": False}})
    assert found == ["email confirmation is off", "Google sign-in is off"]


def test_it_reads_the_public_settings_page_with_the_publishable_key() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://abc.supabase.test/auth/v1/settings"
        assert request.headers["apikey"] == "sb_publishable_x"
        return httpx.Response(200, json=GOOD)

    transport = httpx.MockTransport(answer)
    found = read_settings("https://abc.supabase.test/", "sb_publishable_x", transport=transport)
    assert found == GOOD
