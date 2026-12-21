---
name: technical-drawing
description: "Export a native TechDraw drawing sheet (A4 PDF/SVG) with a template, title block, projected views and full geometry-derived dimensions."
requires-tools:
  - export_drawing
  - dimension_drawing
  - add_dimension
  - check_drawing
  - preview_drawing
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
   - `dimensions`: defaults to `"full"` — generates geometry-derived
     dimensions for the orthographic views (overall extents per model axis,
     feature spans, diameters of full/split circles, radii of corner/fillet
     arcs, and circle centre positions; no candidate cap) and runs a
     dimension check before exporting. `"overall"` adds only overall sizes +
     full-circle diameters; `"none"` adds none. Missing/mismatched dimensions
     block export unless `allow_incomplete=true`; overlap/out-of-frame
     findings are non-blocking warnings in `data.dimension_check`. Automatic
     placement is collision-free against views, the title block, manual
     dimensions and other annotations, and dimensioned layouts reserve space
     around each view. Isometric views are not dimensioned.
3. Dimension an EXISTING page with `dimension_drawing(page)` (replaces the
   generated set, adopts manual dimensions with the same measurement) and
   inspect it with `check_drawing(page)` (errors = missing/mismatch/corrupt;
   warnings = overlap/overlap_view/overlap_title_block/out-of-frame). Add a
   single annotation with
   `add_dimension(page, view, type, references)` — never hand-write
   `TechDraw::DrawViewDimension` objects or pick vertex indexes in
   `execute_code`. Use `preview_drawing(page)` to view the sheet.
4. Report the exported file path and format, plus the dimension check summary
   (created/adopted counts, errors, warnings).

## Console / headless limitation

`TechDrawGui` (which exports PDF/SVG) needs a GUI-enabled FreeCAD process
(desktop FreeCAD or the freecad-mcp GUI service). In the console binary
(`freecadcmd` / `freecad -c`) `export_drawing` fails loudly with an actionable
error. Do not work around it by rendering the sheet yourself — pass the error
to the user and use the GUI-based path.
