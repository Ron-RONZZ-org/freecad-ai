# AGENTS.md — resources Agent Instructions

## Summary

Static assets shipped in the repository: workbench/preferences icons and the
bundled Lucide icon SVGs used by the Qt UI.

## Purpose and Expected Behavior

- `resources/icons/freecad_ai.svg` — workbench icon (`paths.get_icon_path`);
  `resources/icons/preferences-freecadai.svg` — sidebar icon for the
  Preferences page (icon dir registered via `Gui.addIconPath` in
  `InitGui.py`, `paths.get_icons_dir`).
- `resources/icons/lucide/*.svg` — Lucide icons (`copy`, `plus`, `minus`,
  `arrow-up`, `arrow-down`, `square`) rendered and theme-tinted by
  `freecad_ai/ui/icons.py` (`themed_icon`, `tinted_pixmap`) for message
  copy and chat/profile buttons.
- `resources/icons/lucide/LICENSE` — the ISC licence notice for Lucide.

## Constraints and Invariants

- **Any added Lucide SVG must keep the `LICENSE` file alongside** (ISC
  attribution) and use the Lucide source (do not hand-draw replacement
  glyphs). Reference icons from `freecad_ai/ui/icons.py` — never inline
  hand-built glyphs in message HTML.
- **Icons are monochrome Lucide SVGs**; colour comes from runtime tinting
  (`QPainter` SourceIn) so light/dark FreeCAD themes both work. Keep icons
  at the standard 24×24 viewBox.
- Do not put generated/compiled/secret files here; no runtime downloads of
  icons (offline workbench).
- `resources/` (lowercase) is Qt/message-asset space; `Resources/` (uppercase)
  is FreeCAD workbench documents — keep them distinct.

## Input/Output Expectations

SVG files load via `QIcon`/`tinted_pixmap`; missing icons return empty
`QPixmap`/`QIcon` and callers fall back gracefully. `paths.py` exposes icon
paths/dir.

## Documentation Reference

`README.md` §License, `freecad_ai/ui/AGENTS.md` (icons helper),
`freecad_ai/ui/icons.py` docstring, `tests/unit/test_icons.py`.

## Domain-Specific Rules for Agents

- Add new icons by downloading the Lucide SVG into `resources/icons/lucide/`
  (licence file retained), referencing it by name in `icons.py`/callers, and
  testing that paths resolve and tinting renders.
- Keep the CC0 licence for the workbench icon (`LICENSE-ICON`); do not
  relicense icons.
