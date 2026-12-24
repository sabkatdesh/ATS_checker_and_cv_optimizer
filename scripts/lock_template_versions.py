"""Write or check templates/cv/versions.lock.

uv run python scripts/lock_template_versions.py          # write (refuses an un-bumped change)
uv run python scripts/lock_template_versions.py --check  # exit 1 if the lock is stale
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.rendering.versions import LOCK_PATH, compute_lock, problems, read_lock  # noqa: E402


def main(argv: list[str]) -> int:
    current, recorded = compute_lock(), read_lock()
    issues = problems(current, recorded) if recorded else []
    if "--check" in argv:
        for line in issues or ([] if recorded else ["no lock file yet"]):
            print(line)
        return 1 if issues or not recorded else 0
    # Writing is allowed for new templates, version bumps and a renderer bump; never silently.
    blocking = [i for i in issues if "bump" in i and "run scripts" not in i]
    if blocking:
        print("\n".join(blocking))
        return 1
    LOCK_PATH.write_text(json.dumps(current, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {LOCK_PATH.name}: {len(current['templates'])} templates")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
