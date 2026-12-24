"""The one Jinja environment for CV templates: autoescape on, no silent undefined values."""

from functools import cache
from pathlib import Path

import jinja2

from app.rendering.i18n import bengali_spans, digits
from app.rendering.registry import TEMPLATES_CV_DIR


def build_env(root: Path = TEMPLATES_CV_DIR) -> jinja2.Environment:
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(root),
        autoescape=True,  # every template, including .css: CV text must never become markup
        undefined=jinja2.StrictUndefined,
        keep_trailing_newline=True,
    )
    env.filters["t"] = bengali_spans
    env.filters["digits"] = digits
    return env


@cache
def shared_env() -> jinja2.Environment:
    return build_env()
