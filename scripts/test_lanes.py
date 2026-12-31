"""Run the backend tests as parallel pytest processes: ``python scripts/test_lanes.py``."""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_OWN_LANES = {"rendering": "tests/unit/rendering", "adapters": "tests/unit/adapters"}


def _children(folder: str) -> list[str]:
    """Test files and test folders directly inside ``folder``."""
    found = []
    for path in sorted((ROOT / folder).iterdir()):
        is_folder = path.is_dir() and any(path.rglob("test_*.py"))
        is_file = path.is_file() and path.name.startswith("test_") and path.suffix == ".py"
        if is_folder or is_file:
            found.append(path.relative_to(ROOT).as_posix())
    return found


def lanes() -> dict[str, list[str]]:
    plan = {name: [folder] for name, folder in _OWN_LANES.items()}
    plan["unit"] = [p for p in _children("tests/unit") if p not in _OWN_LANES.values()]
    plan["rest"] = [p for p in _children("tests") if p != "tests/unit"]
    return plan


def main(argv: list[str]) -> int:
    with tempfile.TemporaryDirectory(prefix="lanes-") as temp:
        running = {}
        for name, paths in lanes().items():
            log = (Path(temp) / f"{name}.log").open("w+", encoding="utf-8", errors="replace")
            command = [sys.executable, "-m", "pytest", *paths, f"--basetemp={temp}/{name}", *argv]
            proc = subprocess.Popen(  # noqa: S603 - fixed command, our own paths
                command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT
            )
            running[name] = (proc, log)
        failed = 0
        for name, (proc, log) in running.items():
            code = proc.wait()
            log.seek(0)
            tail = log.read().strip().splitlines()[-(1 if code == 0 else 40) :]
            log.close()
            print(f"[{name}] exit {code}", *tail, sep="\n  ")
            failed += code != 0
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
