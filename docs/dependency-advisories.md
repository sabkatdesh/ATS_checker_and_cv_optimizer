# Accepted dependency advisories

CI runs `pip-audit` and `npm audit` on every pull request and weekly. An advisory is listed here
only when it cannot be fixed yet or does not reach this application. Each entry is repeated as
`--ignore-vuln` in `.github/workflows/security.yml`. Review this list when upgrading.

| Package | Advisory | Why it is accepted |
|---|---|---|
| langgraph-sdk 0.3.15 | PYSEC-2026-4240 | Its authorization decorators are never used. `langgraph` 1.2.1 does not allow the fixed version |
| orjson 3.13.0 | PYSEC-2026-4403 to 4406 | No fixed release yet. It serialises graph state inside `langgraph`; request bodies are not parsed with it |
| pillow 13.0.0 | CVE-2026-137940 | No fixed release yet. `ImageMath` is never used |
| weasyprint 68.1 | PYSEC-2026-3412 | Needs presentational hints, which are off |
| weasyprint 68.1 | PYSEC-2026-3940 | The bypass needs attachments or metadata from untrusted input; only our own templates are rendered |
| weasyprint 68.1 | PYSEC-2026-4311 | Needs Ghostscript, which the image does not have; photos are re-encoded before rendering |

`weasyprint` 70 fixes the last two. It changes page layout, so upgrade it on its own, with new
visual baselines.
