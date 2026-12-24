"""Regenerate supabase/migrations/20261224000000_templates_catalog.sql from the manifests.

uv run python scripts/sync_templates_sql.py          # rewrite the file
uv run python scripts/sync_templates_sql.py --check  # exit 1 if it is out of date
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.rendering.catalog_sql import render_sql  # noqa: E402
from app.rendering.registry import load_registry  # noqa: E402

TARGET = ROOT / "supabase" / "migrations" / "20261224000000_templates_catalog.sql"


def main(argv: list[str]) -> int:
    wanted = render_sql(load_registry())
    if "--check" in argv:
        have = TARGET.read_text(encoding="utf-8").replace("\r\n", "\n") if TARGET.exists() else ""
        if have != wanted:
            print("migration is out of date: run scripts/sync_templates_sql.py")
            return 1
        return 0
    TARGET.write_text(wanted, encoding="utf-8", newline="\n")
    print(f"wrote {TARGET.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
