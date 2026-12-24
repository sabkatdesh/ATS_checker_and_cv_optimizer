"""WeasyPrint URL fetcher that only serves our own files and inline data."""

from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from weasyprint.urls import URLFetcher

from app.rendering.registry import REPO_ROOT

ALLOWED_ROOT = (REPO_ROOT / "templates").resolve()


class FetchBlocked(Exception):
    """A document tried to load something outside the allow-list."""


def _local_path(url: str) -> Path:
    return Path(url2pathname(unquote(urlparse(url).path))).resolve()


def is_allowed(url: str) -> bool:
    """`data:` URIs, and existing files under templates/ (symlinks resolved first)."""
    scheme = urlparse(url).scheme.lower()
    if scheme == "data":
        return True
    if scheme == "file":
        path = _local_path(url)
        return path.is_relative_to(ALLOWED_ROOT) and path.is_file()
    return False


class AllowlistFetcher(URLFetcher):
    """Pass as `url_fetcher=`. Blocked loads are logged by WeasyPrint and skipped."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(allowed_protocols=("data", "file"), allow_redirects=False, **kwargs)

    def fetch(self, url: str, headers: dict[str, str] | None = None) -> Any:
        if not is_allowed(url):
            raise FetchBlocked("resource not allowed")
        return super().fetch(url, headers)
