# AGENTS.md — utils Agent Instructions

## Summary

Small cross-cutting utilities with no FreeCAD/Qt dependencies at import
time: secret sources (`file:`/`cmd:`), hidden child-process helpers, viewport
capture/image conversion, and the offline FreeCAD API docs index.

## Purpose and Expected Behavior

- **`secret_source.py`** — `secret_source_kind(value)` (`"cmd"`, `"file"` or
  `None` for literal) and `resolve_secret(value)`; `file:` expands `~` and
  env vars, reads trimmed text, rejects empty/unreadable files; `cmd:` runs
  the command with shell and a 10 s timeout returning trimmed stdout;
  `SecretSourceError(ValueError)` names the source and error but **never the
  secret**. Uses `proc.hidden_process_kwargs()`.
- **`proc.py`** — `hidden_process_kwargs()` prevents console windows on
  Windows (no-op POSIX); `hidden_process_group_kwargs()` adds process-group
  isolation (POSIX `start_new_session`, Windows new process group + hidden
  window) used for AppImage/sandbox children; `terminate_process_group(proc)`
  sends SIGTERM then SIGKILL to the whole group (injectable clock/sleep for
  tests), shared by `core/headless.py` and the sandbox pre-check.
- **`viewport.py`** — `capture_viewport_image(width, height, background)`
  saves the active FreeCAD view via `FreeCADGui` to a temp PNG and returns
  bytes or `None` when no GUI/view; the 3D viewport uses its `saveImage`,
  and a TechDraw sheet (an MDI view without `saveImage`) falls back to
  grabbing the active Qt MDI subwindow; image resize/base64 helpers and
  `to_content_block`/`make_image_content_block` for chat/API payloads;
  `RESOLUTION_PRESETS` (`low`/`medium`/`high`).
- **`api_docs.py`** — offline search over FreeCAD's shipped Python sources
  (`resolve_module_roots`, `build_index`, `search`, `get_index`,
  `format_entries`); index built on first use (~7k entries) and cached per
  session; backs `tools/api_docs_tools.py::search_freecad_api`.

## Constraints and Invariants

- **Stdlib only; no top-level FreeCAD/PySide imports** so these modules stay
  importable from tests/plain Python and from MCP/headless contexts.
- **Never log or return secret values** on error paths; error messages name
  the spec/path/command only. Keep `SecretSourceError` a `ValueError` so MCP
  start paths report it like a bad token.
- **Timeout every external command** (`_TIMEOUT = 10`) and pass hidden-process
  kwargs to avoid console flicker on Windows.
- **Viewport capture is GUI-only** (`FreeCADGui.ActiveDocument.ActiveView`);
  return `None` on import/absence failure instead of raising; always clean
  temporary files.
- **API docs index must reflect the running FreeCAD install**, not the repo's
  static text; keep search deterministic and bounded.

## Input/Output Expectations

Pure functions/dataclasses; `resolve_secret` returns a string or raises
`SecretSourceError`; `capture_viewport_image` returns `bytes | None`;
`to_content_block` raises `ValueError` for malformed image data; docs search
returns `ApiEntry` records.

## Documentation Reference

`README.md` §Secure API key storage, `freecad_ai/core/AGENTS.md`
(executor/headless process helpers), `freecad_ai/mcp/AGENTS.md` (token
resolution), `freecad_ai/tools/AGENTS.md` (API docs tool).

## Domain-Specific Rules for Agents

- Add tests for new utilities in `tests/unit/test_*.py`; never invoke real
  keyring/cloud commands in tests (mock subprocess / use temp files).
- Keep helpers small and generic; app-specific logic belongs in the owning
  module.
