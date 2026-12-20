# TechDraw dimensioning — design

Date: 2026-12-20
Status: implemented

## Problem

`export_drawing(dimensions=true)` only added one overall width/height per
model axis (globally deduplicated across views) and diameters of visible full
circles, with no report of what was missing. The agent had to hand-write
`TechDraw::DrawViewDimension` objects in `execute_code`, picking raw vertex
indexes and page offsets. Real sheets ended up under-dimensioned, dimensions
were added inconsistently, and nothing told the model when a sheet was done.
A failed session (`session_20261220_183807.json`) exhausted its tool budget
on sandbox/document failures before any dimension work happened.

## Approach (Option A)

1. **Geometry-derived candidate spec** (`freecad_ai/tools/drawing/spec.py`)
   - Built from the projected visible geometry of each orthographic
     `DrawProjGroupItem` (`getVisibleVertexes` / `getVisibleEdges`).
   - View-local coordinates are page millimetres (model × group scale); every
     expected value is divided by the scale so it equals TechDraw's
     `getRawValue()`.
   - Candidate kinds: `DistanceX`, `DistanceY`, `Diameter`, `Radius` (and
     manual `add_dimension` also supports `Distance`, `Angle`).
   - Sources:
     - overall extents — one per model axis (X/Y/Z) across views (legacy
       dedupe preserved);
     - straight feature edges in **significant connected components**
       (components smaller than 10 % of the view bbox diagonal are ignored —
       engraved text glyphs are fragmented into many tiny components); spans
       equal to the view extent are deduped as the overall dimension;
     - full circles → Diameter;
     - arc groups by centre/radius whose total sweep ≥ 1.7π → Diameter
       (interrupted circle rims); other significant arcs → Radius, one per
       distinct radius value per view (corner fillets);
     - circle centre positions: `DistanceX` from the view's left extreme
       vertex and `DistanceY` from its bottom extreme vertex to the circle
       centre vertex.
   - No candidate cap: crowding is a warning, never a truncation.
   - Orphan vertices not referenced by an edge or circle centre are ignored
     (a stray TechDraw vertex used to poison overall extents).

2. **First-class annotation** (`annotate.py`, `tools.py`)
   - `dimension_drawing(page, mode="full"|"overall")` — generates/replaces the
     `FCAIDim_*` set, adopts existing manual dimensions with the same
     measurement (view + compatible type family + value), applies the sheet
     ISO style (font 5 mm, arrow 3.5 mm, ISO oriented, `ScaleType="Page"`,
     `FormatSpec`), marks generated dims with a `FCAIDimKey` property, and
     packs placements into interval-packed lanes on the freer side of each
     view (choosing left/right and above/below from sibling/frame margins).
   - `add_dimension(page, view, type, references, x?, y?, format?)` — one
     validated explicit dimension (`UserDim_*`), replacing raw code.
   - `preview_drawing(page)` — SVG→PNG preview via QtSvg, returned as an
     image, replacing hand-rolled sandbox/Qt screenshots.

3. **Checker** (`check.py`)
   - `check_drawing(page, mode)` / `check_page_dimensions(...)` compares
     existing dimensions against the candidate spec:
     - errors: `missing`, `mismatch` (value differs), `corrupt` (zero/none);
     - info: `extras`, `adopted`;
     - warnings (non-blocking): estimated text-box `overlap` pairs and
       `out_of_frame`; `DistanceY` text is treated as rotated.
   - `ok = no errors`. Overlap/out-of-frame warnings never block.

4. **Export integration** (`export.py`)
   - `export_drawing(dimensions="full")` is the default (`"overall"`,
     `"none"`, booleans still accepted).
   - Runs the dimension check before export; errors block export unless
     `allow_incomplete=true`. `data.dimensions` (manifest) and
     `data.dimension_check` (report) are returned; a preview PNG is included
     in `images` by default (`preview=false` disables).
   - Output summary appends created/adopted counts and check summary.

5. **Prompt/tool descriptions + docs**
   - The workflow lives in the `export_drawing` / `dimension_drawing` /
     `check_drawing` / `add_dimension` tool descriptions and in
     `skills/technical-drawing/SKILL.md` (kept out of `tool_guidance.py` so
     the chat system prompt stays under its 5600-character budget).
   - `ui/techdraw_dim_refresh.py` refreshes `UserDim_*` dimensions too.

## Acceptance

User-simulation on `~/CAD/FreeCAD-export/watercup_final_with_drawings.FCStd`
(backup first, work on the original, leave modified in place):

- both `WaterCup_Assembly_Sheet_2` and `FlipTab_Part_Drawing` covered by the
  full dimension set;
- `check_drawing` reports no errors (overlap/out-of-frame warnings at most);
- fresh SVG/PDF exports and preview PNGs written for inspection.

## Tests

- `tests/unit/test_drawing_dimensions.py` — spec/annotate/check/tool schema.
- `tests/unit/test_drawing_tools.py` — existing export/layout/reuse tests
  updated for the package split and full default.
- `tests/integration/test_drawing_techdraw_gui.py` — real GUI export (box, 3
  dimensions, check ok).
- `tests/integration/test_drawing_dimensioning_gui.py` — real GUI part with a
  hole: full dimension set (diameter + centre position), check ok.
