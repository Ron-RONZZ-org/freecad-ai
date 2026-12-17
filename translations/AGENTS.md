# AGENTS.md — translations Agent Instructions

## Summary

Qt translation catalogs for the workbench UI: German source `.ts`, compiled
`.qm`, helper scripts.

## Purpose and Expected Behavior

- `freecad_ai_de.ts` — extracted translatable strings (contexts like
  `SettingsDialog`, `ChatDockWidget`, `MessageView`), with German
  translations.
- `freecad_ai_de.qm` — compiled binary loaded at runtime via
  `freecad_ai/i18n.py`; **never edit by hand** (regenerate).
- `update_translations.sh` — re-extracts all strings from `InitGui.py` and
  `freecad_ai/**/*.py` containing `translate(` / `QT_TRANSLATE_NOOP(`
  (using `pylupdate5`/`pyside2-lupdate` if available), then compiles with
  `lrelease` or the pure-Python fallback `compile_ts.py`.
- `compile_ts.py` — fallback `.ts` → `.qm` compiler.

## Constraints and Invariants

- **`translate()`/`QT_TRANSLATE_NOOP` require string literals** — `pylupdate`
  only extracts literals; loop labels must be wrapped in
  `QT_TRANSLATE_NOOP("Context", "literal")` at the table definition. Never
  pass variables or conditional expressions directly to `translate()`.
- **Keep translation context names stable** (e.g. `"SettingsDialog"` for all
  settings pages/dialog strings) so existing translations apply; move a
  string between contexts only when intentional.
- **Do not hand-edit `.qm`**; edit `.ts` for German wording and regenerate.
  Missing German strings should be added to `.ts` with matching context/source.
- Do not put secrets or environment-specific content in translations.

## Input/Output Expectations

Run `cd translations && bash update_translations.sh` (or from repo root
`bash translations/update_translations.sh`) after changing translatable
strings; it rewrites `.ts` and recompiles `.qm`. `--list-sources` lists the
Python files scanned.

## Documentation Reference

`freecad_ai/i18n.py`, `README.md` §Translations, root `AGENTS.md`
(literal-string rule).

## Domain-Specific Rules for Agents

- After UI string changes, run the update script and commit both `.ts` and
  `.qm` changes together with the code.
- Review extracted string contexts; avoid duplicate/orphaned contexts and
  untranslatable concatenated sentences.
