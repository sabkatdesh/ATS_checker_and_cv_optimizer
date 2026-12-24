# Bundled fonts

All fonts are licensed under the SIL Open Font License 1.1 (see `licenses/`).
Sources: Google Fonts repository (`ofl/` folders), commit ba5b6e57f9ba.

The files are fixed-weight instances made from the variable originals with fontTools
(`fontTools.varLib.instancer`), so WeasyPrint does not depend on variable-font support:

| Family | Files | Used for |
|---|---|---|
| Inter (opsz 14) | 400 500 600 700 | Latin sans text |
| Inter Tight | 500 600 700 | Latin sans headings |
| Source Serif 4 (opsz 12) and Display (opsz 36) | 400 600 700 / 600 700 | Latin serif |
| Fraunces (opsz 48) | 300 400 600 | Latin display serif |
| Hind Siliguri | 400 500 600 700 | Bengali body |
| Noto Sans Bengali, Noto Serif Bengali | 400 500 600 700 | Bengali and fallback |

Every template lists a Latin font first and a Bengali font second, so each glyph falls back
per character. Do not rely on system fonts: the render machines have none.
