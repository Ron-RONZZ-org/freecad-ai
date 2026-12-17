---
name: technical-drawing
description: "Export a native TechDraw drawing sheet (A4 PDF/SVG) with a template, title block, and projected views."
requires-tools:
  - export_drawing
---

# Technical Drawing Export

Create a real TechDraw page and export it. Do not draw a sheet by hand from
view geometry, and do not emit an ad-hoc SVG/HTML fallback: that loses the
template, title block, and collision-free layout.

## Workflow

1. Check the model is built and recomputed. Use `get_document_state` if needed.
2. Call `export_drawing`:
   - `format`: `"svg"` or `"pdf"`
   - `filename`: output path, e.g. `~/Desktop/part_A4.pdf`
   - `objects`: required list of object names to project (explicit only;
     there is no implicit all-visible export)
   - `views`: default `["Front", "Top", "Right"]`; add `Left`, `Rear`,
     `Bottom`, `FrontTopRight`, etc. as needed
   - `scale`: numeric drawing scale, default `1.0` (1:1)
   - `projection`: `"First angle"` (ISO, default) or `"Third angle"`
   - `template`: default `A4_Landscape_ISO5457_minimal.svg`; any FreeCAD
     TechDraw template filename or SVG path works
   - `title_block`: optional map of template fields to override, e.g.
     `{"title": "Flip Tab", "drawing_number": "WC-FLIPTAB-001",
       "revision_index": "A", "scale": "1 : 1"}`. Ask for metadata rather
     than guessing; valid fields come from the template (`title`, `creator`,
     `drawing_number`, `revision_index`, `scale`, `sheet_number`,
     `date_of_issue`, `legal_owner_1..4`, `approval_person`,
     `document_type`, `general_tolerances`, `part_material`,
     `language_code`).
   - `dimensions`: set `true` for a dimensioned part drawing — adds one
     overall size per model axis (length/width/height, chosen across the
     orthographic views without duplicates) plus diameter dimensions for
     full circular features. Isometric views are not dimensioned. It needs
     the orthographic views to fit at the requested scale; if the auto-fit
     had to shrink the scale, drop the isometric view or request a smaller
     scale explicitly.
3. Report the exported file path and format.

## Console / headless limitation

`TechDrawGui` (which exports PDF/SVG) needs a GUI-enabled FreeCAD process
(desktop FreeCAD or the freecad-mcp GUI service). In the console binary
(`freecadcmd` / `freecad -c`) `export_drawing` fails loudly with an actionable
error. Do not work around it by rendering the sheet yourself — pass the error
to the user and use the GUI-based path.
