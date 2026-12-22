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
     block export unless `allow_incomplete=true`; hard annotation overlaps
     block only when `allow_overlap=false` (default true) and are otherwise
     reported in `data.dimension_check`. `density_policy="auto"` (default)
     plans unpinned templates before HLR (enlarging before reducing scale),
     re-plans layout/scale when the template escalates on hard overlaps
     (larger ISO template, portrait→landscape fallback, then smaller
     standard scale); `"fixed"` keeps the requested sheet. Minimum
     annotation spacing is enforced: 3 mm between labels, 2 mm between a
     label and unrelated lines, 12 mm linear/callout step, and view/title/
     frame clearances; spacing violations block `allow_overlap=false` and
     feed density escalation. Re-running with the same `page_name`
     regenerates a stale tool-created page rather than reusing its layout
     and cleans up older auto-suffixed generated duplicates; hand-authored
     pages are never deleted. Placement
     accounts for text boxes, leaders, extension/dimension lines, views, the
     title block and existing manual dimensions. Isometric views are not
     dimensioned.
3. Dimension an EXISTING page with `dimension_drawing(page)` (replaces the
   generated set, adopts manual dimensions with the same measurement;
   accepts `allow_overlap`; annotation-only — it never changes template,
   scale or view layout, so regenerate with `export_drawing` if the sheet
   needs a larger template or re-fitted scale) and inspect it with
   `check_drawing(page)` (errors = missing/mismatch/corrupt; warnings =
   overlap/label_too_close/label_line_too_close/line_too_close/
   overlap_view/view_too_close/overlap_title_block/title_block_too_close/
   frame_too_close/out-of-frame/line_crosses_view/leader_crosses_text/
   line_crosses_text/line_crosses_line). Add a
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
