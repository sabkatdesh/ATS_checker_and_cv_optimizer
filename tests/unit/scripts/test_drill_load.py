import itertools

import httpx

from scripts.drill_load import drill, p95

API = "https://api.example.test"


class Api:
    def __init__(self, *, double_charges: bool = False, broken: bool = False) -> None:
        self.ids = itertools.count()
        self.keys: dict[str, str] = {}
        self.double_charges, self.broken = double_charges, broken

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/auth/v1/token":
            return httpx.Response(200, json={"access_token": "t"})
        if self.broken:
            return httpx.Response(500)
        key = request.headers["idempotency-key"]
        if self.double_charges or key not in self.keys:
            self.keys[key] = f"s{next(self.ids)}"
        return httpx.Response(202, json={"thread_id": self.keys[key], "price": 10})


def run(api: Api):
    client = httpx.Client(transport=httpx.MockTransport(api))
    users = [f"u{i}@example.test" for i in range(4)]
    return drill(client, API, "https://abc.supabase.test", "key", users, "pw")


def test_every_start_answered_and_a_double_click_makes_one_job() -> None:
    report = run(Api())
    assert report.problems == []
    assert report.statuses == {202: 4}


def test_a_double_click_that_makes_two_jobs_is_reported() -> None:
    assert run(Api(double_charges=True)).problems == ["a double click started two CVs"]


def test_server_errors_are_reported() -> None:
    assert "4 starts answered with a server error" in run(Api(broken=True)).problems


def test_p95_of_a_short_list_is_its_slowest() -> None:
    assert p95([1.0, 2.0, 3.0]) == 3.0
