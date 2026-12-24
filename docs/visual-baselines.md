# Visual baselines for the CV templates

`tests/visual/baselines/<template>/<persona>-p<N>.png` are 100 dpi greyscale renders of every
template with four fixture CVs: the template's own domain persona, `torture` (long unbroken
tokens, mixed scripts), `fresher-short` (one page) and `govt-bn` (Bangla). The test
`tests/visual/test_visual_templates.py` re-renders each case and fails when more than 0.5% of
the pixels differ by more than 16/255. It only runs on Linux: Windows draws the same fonts with
different anti-aliasing.

## Run the check

WSL Ubuntu (once, builds a small venv with the pinned dependencies):

```
bash scripts/wsl_visual_env.sh
~/.venvs/cvo-visual/bin/python -m pytest tests/visual -q -o addopts=""
```

CI runs the same tests in the `visual` job on `ubuntu-24.04`. A failing case writes
`tests/visual/baselines/_out/<case>.new.png` and `.diff.png`; CI uploads them as an artifact.

## Change a template on purpose

1. Edit the template, bump `version` in its `manifest.yaml`, run
   `scripts/lock_template_versions.py` and `scripts/sync_templates_sql.py`.
   A change to `_partials`, `_base.css` or the fonts bumps `RENDERER_VERSION` instead.
2. In WSL: `~/.venvs/cvo-visual/bin/python scripts/update_visual_baselines.py --only <id>`.
   The script refuses to run on Windows or while `versions.lock` is stale.
3. Look at the changed PNGs, then commit them in the same commit as the version bump.
4. Rebuild the thumbnail: `scripts/build_thumbnails.py --only <id>`.

## If CI differs from WSL

The fonts are bundled and fontconfig is never consulted, so the only variance left is the
Pango, HarfBuzz and FreeType versions. If a case passes in WSL but fails in CI by more than the
threshold, regenerate the baselines from CI's own render (download the `visual-new` artifact),
look at them, and commit those instead.
