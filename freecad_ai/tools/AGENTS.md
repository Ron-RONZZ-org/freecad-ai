# AGENTS.md — tools Agent Instructions

## Summary

Tool abstractions/registry, built-in FreeCAD tool handlers, and the tool
families that extend them (FEM, TechDraw export, parameter tables, API docs
search, optimisation, macro runner, reranker).

## Purpose and Expected Behavior

- **`registry.py`** — `ToolParam`, `ToolDefinition` (name, description,
  parameters, handler, category, optional `lazy_params`, `main_thread`),
  `ToolResult` (`success`, `output`, `data`, `error`, `images`), and
  `ToolRegistry`. `is_mutating_tool(name, category)` trades conservatively:
  categories `modeling`/`file` plus tool names `execute_code`,
  `execute_code_headless`, `run_macro`, `undo`, `redo`.
- **`setup.py`** — `create_default_registry(include_mcp=True, extra_tools=None)`
  registers built-ins, FEM, API docs, parameter, drawing tools, scans user
  tools (from `USER_TOOLS_DIR`, optional FreeCAD macro dir), and integrates
  connected MCP servers.
- **`freecad_tools.py`** — the main FreeCAD handlers (`ALL_TOOLS`); all calls
  act on the currently active document. `list_properties` is the read-only
  inspector for Data and ViewObject properties; `modify_property` reaches
  ViewObject properties (`ViewObject.<name>` or a bare-name fallback) and
  treats a same-value write as a no-op (no `setattr`, no recompute).
  `open_document` temporarily suspends TechDraw's automatic page restore
  updates (`GlobalUpdateDrawings`/`AllowPageOverride`) and restores the
  preferences afterwards, so opening heavy or stale drawing documents does
  not block in synchronous/async HLR.
  `execute_code`/`run_macro`/`run_skill_script` pass a Qt event-pump as the
  executor's `wait_hook`, surface `sandbox_restore_failed` + document key in
  `ToolResult.data` for the GUI confirmation, and announce a user-approved
  `sandbox_skipped` pre-check in the output.
- **`executor_utils.py`** — `MainThreadToolExecutor` and Qt-aware
  `QtMainThreadToolExecutor`; `run_on_main(fn)` dispatches from a worker
  thread; `current_thread_interrupted()` supports cancellation.
- **`drawing/`** — native TechDraw drawing package (`drawing_tools.py` is a
  compatibility facade re-exporting its names).
  - `common.py` — shared constants/helpers (`_VIEW_AXES`, `_mm_value`,
    `parse_dimension_mode`, view readiness, circle helper), plus
    `suspend_document_page_updates` (guards `open_document` restore against
    TechDraw page HLR) and `isolate_page_updates` (temporarily clears
    `KeepUpdated`/touched state on unrelated pages, keeps the target page
    computeable, and restores page flags and update preferences afterwards).
  - `layout.py` — template frame/title rects (SVG root width/height parsed
    in mm), standard scale selection and view layout planning (computed
    before HLR in one projection pass). Dimensioned layouts reserve an
    annotation band around each view that grows with the number of views.
    `_plan_projection_layout_with_templates`
    evaluates template variants together with the requested-scale cap
    (largest scale wins; ties prefer larger spacing then the smaller/first
    template) so `density_policy="auto"` enlarges the sheet before scaling
    down. Stock template paths saved from a stale AppImage mount resolve by
    basename under the current FreeCAD resource directory.
  - `footprint.py` — shared annotation text/footprint model (rendered value
    string via `FormatSpec` with TechDraw `%w` trailing-zero trimming,
    rotated `DistanceY`/callout extent, padding, page-space view
    origin/anchor, `AnnotationGeometry`) used by both placement and the
    checker. Defines the minimum-spacing contract: 3 mm label gap, 2 mm
    label-line/line-line gap, 3 mm view/frame clearance, 12 mm lane and
    callout pitches, 8 mm view-to-annotation gap.
  - `segments.py` — page-space segment/rectangle (Liang–Barsky),
    segment/segment collision primitives, and fast bounds-gated distance
    helpers (`segment_box_within`, `segments_within`); adapted from TechDraw
    Studio (MIT, see `THIRD_PARTY_NOTICES.md`).
  - `candidates.py` — concrete placement options with full leader,
    extension and dimension-line geometry; linear candidates use calibrated
    text-to-line offset (applied per side so the dimension line stays clear
    of the view on `above`/`left` sides too), 12 mm lanes and along-line
    label shifts (short-span labels sit outside with a line gap), callouts
    use radial leader options with 12 mm slots, a diameter corridor and max
    leader length.
  - `solver.py` — conflict-list scoring over candidate options with
    deterministic simulated annealing, greedy initialisation and
    conflict-directed single/pair repair; hard conflicts are text overlap,
    minimum label/label-line/line-line spacing violations, segment-through-
    text, view/title/frame clearance violations (including a dimension line
    crossing its own view; extension lines may start on their own view);
    line-line crossings are strongly penalised soft conflicts except against
    the title/frame.
  - `density.py` — sheet density escalation policy (`auto`: enlarge an
    unpinned ISO template including portrait→landscape fallback when no
    larger same-orientation stock template exists, then reduce scale;
    `fixed`: stay on the requested sheet) and hard-overlap warning filters.
  - `spec.py` — geometry-derived dimension candidates (`build_dimension_spec`)
    derived from projected view geometry: overall extents (one per model axis
    across views), significant-component feature spans (connected-component
    and length filtering ignore engraved-text/detail fragments), full circles
    and interrupted-circle arc groups as Diameters, hull/fillet arcs as Radii
    (one per radius, ignoring arcs sweeping < `_MIN_ARC_SWEEP`), and circle
    centre positions via centre vertices (using the referenced vertex
    coordinates so expected value matches TechDraw's raw value). Overall
    extents use edge endpoints only — arc-centre vertices exposed by 26.3 are
    not geometry points. No
    candidate cap; expected values divide by the group scale. View-local
    geometry points are normalised into the dimension-anchor frame (TechDraw's
    visible-geometry Y axis is inverted relative to page/dimension Y) by
    `_view_xy`. Pure and unit-testable
    (`ViewGeom`/`EdgeGeom`/`DimensionCandidate`).
  - `refs.py` — stable geometry signatures for dimension references
    (`build_geometry_signature`, `resolve_references`,
    `resolve_dim_references`). TechDraw `EdgeN`/`VertexN` indexes are HLR
    ordering and can shift between FreeCAD versions; candidates persist a
    JSON `FCAIGeomSpec` (circle centre/radius or vertex coordinates) so
    existing dimensions can be validated and re-resolved against current
    view geometry.
  - `annotate.py` — creates `DrawViewDimension` objects with the sheet ISO
    style (font 5 mm, arrow 3.5 mm, ISO oriented), places them through the
    global candidate/conflict solver (view geometry, title block,
    manual/adopted dimensions are obstacles; linear dimensions use both
    sides and along-line label shifts, callouts use radial leader options),
    marks them `FCAIDimKey` and `FCAIGeomSpec`, adopts existing valid manual
    dimensions with the same measurement, re-resolves existing references by
    signature, and replaces previously generated `FCAIDim_*` dimensions
    idempotently. Invalid dimensions and unresolvable references are never
    adopted. Placement warnings are reported in the manifest; candidates are
    never capped. Also provides `add_manual_dimension` (`UserDim_*`).
  - `check.py` — coverage/value/overlap report: missing, mismatch, corrupt,
    invalid_state, invalid_reference, extras, adopted; warnings for `overlap`, `label_too_close`,
    `label_line_too_close`, `line_too_close`, `overlap_view`,
    `view_too_close`, `overlap_title_block`, `title_block_too_close`,
    `frame_too_close`, `out_of_frame`, `leader_crosses_text`,
    `line_crosses_text`, `line_crosses_line` and `line_crosses_view` using
    the shared `AnnotationGeometry` footprint and spacing contract (`ok` is
    true when no missing/mismatch/corrupt errors remain).
  - `export.py` — `export_drawing` creates a TechDraw page from explicit
    `objects` (requires GUI), fits views, waits for HLR, applies dimensions
    (`dimensions="full"` default; `"overall"` = legacy overall sizes + full
    circle diameters; `"none"`), runs the dimension check (missing/mismatch
    block export unless `allow_incomplete=true`; hard overlaps block only
    when `allow_overlap=false`, default true), exports SVG/PDF, returns
    `data.dimensions`, `data.dimension_check`, `data.density` and a preview
    PNG image. `density_policy="auto"` (default) plans against unpinned
    template variants before HLR (enlarge before reducing scale), escalates
    an unpinned sheet on remaining hard overlaps, and **re-plans scale,
    spacing and view positions** whenever the template changes (larger ISO
    template, portrait→landscape fallback, then smaller standard scale);
    `"fixed"` stays on the requested sheet. Reuse validates the actual
    template, scale, spacing and view positions against a fresh layout plan;
    stale or differently-keyed tool-generated pages with the same
    `page_name` (including auto-suffixed old duplicates matched by the
    stored key) are removed and regenerated (refusing when they contain
    user-added objects), while hand-authored pages are never deleted. Sets
    template fields as before (`title_block`, placeholders cleared,
    `sheet_number` default `1 / 1`); relative filenames resolve under the
    export path.
  - `tools.py` — ToolDefinitions: `export_drawing` (`density_policy="auto"`,
    `allow_overlap=true` default), `dimension_drawing` (`allow_overlap=true`
    default; annotation-only), `add_dimension`, `check_drawing`,
    `preview_drawing`. `dimension_drawing` never changes page template,
    scale or view layout; regenerate with `export_drawing` when a larger
    sheet/re-fitted layout is needed.
  - `preview.py` — SVG→PNG raster preview via QtSvg (base64).
- **`progress.py`** — thread-local `progress_context(callback)` /
  `report_progress(message)` for long-running main-thread handlers; the chat
  dock renders progress inside the live tool card (no-op when unset).
- **`fem_tools.py`** — `run_fem_analysis` builds a solve in a headless child
  (CalculiX) using `core/fem.py`.
- **`parameter_tools.py`** — read/edit VarSet and Spreadsheet parameters;
  address parsing/coercion helpers live here.
- **`api_docs_tools.py` / `freecad_ai/utils/api_docs.py`** — `search_freecad_api`
  searches the FreeCAD version's shipped Python sources offline.
- **`macro_runner.py`** — resolves macro identifiers to paths, gated by
  dangerous mode for arbitrary paths; **`optimize_tools.py`** — skill
  optimizer iteration tool; **`reranker.py`** — keyword/LLM tool reranking.

## Constraints and Invariants

- **Handlers return `ToolResult`; never raise raw exceptions out of the
  registry.** Report success/output/error (and images separately from
  `data`, which reaches clients as text).
- **FreeCAD API calls stay in handlers/core** — not in UI code. C++ FreeCAD
  is not thread-safe: handlers default to `main_thread=True`; mark
  `main_thread=False` only for blocking handlers (e.g. headless subprocess
  or optimize iteration) that use `executor_utils` for any main-thread work.
- **Side effects are undo-wrapped / safe:** document-mutating tools should
  cooperate with the executor safety model; never bypass validation.
- **Tool schemas match runtime behaviour:** parameters require explicit
  types/descriptions; `max_tokens`-style rows stay out of tool params;
  reranker only filters schema set, it must never drop pinned tools.
- **No new runtime dependencies**; keep tool code stdlib-only.
- **`drawing.export._handle_export_drawing`** refuses to run in console mode
  and requires explicit `objects` — do not add a silent fallback rendering
  path. Dimension candidates are never capped; crowding is reported as
  overlap warnings, never as a truncation. Hard overlaps are blockable via
  `allow_overlap=false`; `density_policy` defaults to `auto`.
- **`dimension_drawing` is annotation-only**: it must not switch templates,
  rescale or move views. Only `export_drawing` owns page/template/layout
  changes and regeneration; never delete hand-authored pages (no
  `FCAIExportKey`).
- **`macro_runner.resolve_macro_path`** must refuse arbitrary paths unless
  dangerous mode is active; keep the dangerous-mode check at the boundary.

## Input/Output Expectations

Handlers parse JSON-like parameter dicts (with `ToolParam` defaults), return
`ToolResult`; `ToolRegistry.execute(name, args)` validates and dispatches.
`create_default_registry` returns a `ToolRegistry`; MCP tools come in with
lazy params resolved on first use.

## Documentation Reference

`README.md` §Available Tools, `freecad_ai/core/AGENTS.md` (safety layers),
`freecad_ai/mcp/AGENTS.md` (deferred MCP tools), `docs/specs/` feature specs.

## Domain-Specific Rules for Agents

- When adding a tool: add the handler + `ToolDefinition` to the right list,
  register it in `setup.py` if it is a separate module, decide mutating
  status/category, and document it in README's tool table if user-facing.
- Keep exact FreeCAD API usage consistent with the running FreeCAD version;
  prefer existing `fit_*`/enum-safe helpers over hand-rolled calls.
- Update `tests/unit/test_tool_*.py` / `test_registry.py`-class coverage and
  integration tests where geometry is involved.
