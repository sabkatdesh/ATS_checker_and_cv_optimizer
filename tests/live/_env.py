"""Opt-in gate and settings of the live job suite (dev project and local Redis; never CI).

    uv run python .local-docs/progress/run_live.py tests/live

M6_LIVE=1 and an explicit M4_PROJECT_REF are both needed: the URL, the app DSN and the admin
DSN must all point at that project (the remote suite's preflight). Values are never printed.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

from tests.remote._env import RemoteEnv, load_remote_env
from tests.remote._gate import (
    DEV_PROJECT_REF,
    PROJECT_REF_VAR,
    check_backend_role,
    preflight,
)
from tests.remote._helpers import connect_backend

ENABLE_VAR = "M6_LIVE"
SKIP_REASON = f"live suite: set {ENABLE_VAR}=1 and {PROJECT_REF_VAR} to run it on the dev project"
LIVE_DIR = Path(__file__).resolve().parent
ROOT = LIVE_DIR.parents[1]
REDIS_APP_URL = "redis://127.0.0.1:6380/0"  # the API and the workers
REDIS_TEST_URL = "redis://127.0.0.1:6380/15"  # what runs inside the pytest process


@dataclass(frozen=True)
class LiveEnv:
    remote: RemoteEnv = field(repr=False)
    admin_dsn: str = field(repr=False)
    user_a: str
    user_b: str

    @property
    def users(self) -> list[str]:
        return [self.user_a, self.user_b]


def live_enabled() -> bool:
    return os.environ.get(ENABLE_VAR, "").strip() == "1"


def _probe(env: RemoteEnv) -> None:
    with connect_backend(env.db_dsn.get_secret_value(), timeout_s=10) as conn:
        check_backend_role(conn)


def admin_dsn_problem(dsn: str, ref: str) -> bool:
    try:
        info = conninfo_to_dict(dsn)
    except psycopg.ProgrammingError:
        return True
    return ref not in str(info.get("user", "")) and ref not in str(info.get("host", ""))


def load_live_env() -> LiveEnv:
    """Ends the session unless everything points at the one project named explicitly."""
    ref = os.environ.get(PROJECT_REF_VAR, "").strip()
    if not ref:
        pytest.exit(f"live suite needs {PROJECT_REF_VAR}", returncode=2)
    if ref != DEV_PROJECT_REF:
        pytest.exit("live suite runs only against the dev project: refusing to run", returncode=2)
    names = ("M6_ADMIN_DSN", "M6_LIVE_USER_A", "M6_LIVE_USER_B")
    missing = [n for n in names if not os.environ.get(n, "").strip()]
    if missing:
        pytest.exit("live suite needs these variables: " + ", ".join(missing), returncode=2)
    admin, user_a, user_b = (os.environ[n].strip() for n in names)
    if admin_dsn_problem(admin, ref):
        pytest.exit(f"M6_ADMIN_DSN is not of {PROJECT_REF_VAR}: refusing to run", returncode=2)
    remote = preflight(True, load_remote_env, _probe, ref)
    assert remote is not None
    return LiveEnv(remote, admin, user_a, user_b)
