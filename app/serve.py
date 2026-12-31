"""The API process: `python -m app.serve`."""

import os
from collections.abc import Mapping
from typing import Any

import uvicorn


def uvicorn_kwargs(environ: Mapping[str, str]) -> dict[str, Any]:
    return {
        "host": "0.0.0.0",  # noqa: S104 - the platform's router is the only way in
        "port": int(environ.get("PORT", "8000")),
        "proxy_headers": False,  # app/api reads the client IP itself
        "timeout_graceful_shutdown": 20,  # open progress streams must not block a deploy
    }


def main() -> None:
    uvicorn.run("app.main:app", **uvicorn_kwargs(os.environ))


if __name__ == "__main__":
    main()
