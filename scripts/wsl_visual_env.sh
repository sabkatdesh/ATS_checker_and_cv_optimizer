#!/usr/bin/env bash
# Builds (once) a venv in WSL with only what the rendering code and visual tests need, at the
# versions pinned in pyproject.toml. Usage from the repo root inside WSL:
#   bash scripts/wsl_visual_env.sh && ~/.venvs/cvo-visual/bin/python -m pytest tests/visual -q
set -e
VENV="$HOME/.venvs/cvo-visual"
[ -x "$VENV/bin/python" ] && { echo "env present: $VENV"; exit 0; }
python3 -m venv "$VENV"
"$VENV/bin/pip" install -q --disable-pip-version-check \
  weasyprint==68.1 pillow==13.0.0 pypdfium2==5.16.0 fonttools==4.69.1 pyyaml==6.0.3 \
  jinja2==3.1.6 pydantic==2.12.5 pydantic-settings==2.12.0 structlog==26.1.0 \
  pypdf==7.4.2 pytest==9.1.1
echo "env ready: $VENV"
