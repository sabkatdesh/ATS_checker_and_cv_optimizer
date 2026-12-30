from app.serve import uvicorn_kwargs


def test_listens_on_the_platform_port_and_never_trusts_proxy_headers() -> None:
    kwargs = uvicorn_kwargs({"PORT": "9000"})
    assert (kwargs["host"], kwargs["port"]) == ("0.0.0.0", 9000)  # noqa: S104
    assert kwargs["proxy_headers"] is False
    assert kwargs["timeout_graceful_shutdown"] == 20


def test_port_defaults_to_8000() -> None:
    assert uvicorn_kwargs({})["port"] == 8000
