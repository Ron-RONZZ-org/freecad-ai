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
  `execute_code`/`run_macro`/`run_skill_script` pass a Qt event-pump as the
  executor's `wait_hook`, surface `sandbox_restore_failed` + document key in
  `ToolResult.data` for the GUI confirmation, and announce a user-approved
  `sandbox_skipped` pre-check in the output.
- **`executor_utils.py`** — `MainThreadToolExecutor` and Qt-aware
  `QtMainThreadToolExecutor`; `run_on_main(fn)` dispatches from a worker
  thread; `current_thread_interrupted()` supports cancellation.
- **`drawing_tools.py`** — `export_drawing` creates a TechDraw page from
  explicit `objects` (no implicit all-visible export; requires GUI). It
  samples source edges to choose a standard scale/spacing that fits the
  template's free area (excluding the title block) **before** HLR, assigns
  explicit view positions (standard orthographic alignment; orthographic and
  isometric groups spread across the available width with balanced margins
  and gaps), waits for asynchronous TechDraw HLR while pumping Qt events,
  centres the groups, and fails rather than exporting an incomplete sheet. `formats`
  writes PDF and/or SVG from one projection pass; compatible generated
  pages/groups are reused without re-running HLR. Stock template sample
  fields (material/creator/approver placeholders) are cleared unless the
  caller supplies them in `title_block`; `sheet_number` defaults to `1 / 1`
  rather than TechDraw's raw `0 / N` page counter. `dimensions=true` adds
  automatic dimension annotations to orthographic views: one overall size
  per model axis (deduplicated across views) and a diameter for each visible
  full circle, with extra layout padding/spacing reserved for them.
  Relative export filenames resolve under the configured Export path.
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
- **`drawing_tools.export_drawing`** refuses to run in console mode and
  requires explicit `objects` — do not add a silent fallback rendering path.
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
