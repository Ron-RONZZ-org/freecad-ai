# AGENTS.md — hooks Agent Instructions

## Summary

Hook registry and dispatch: discovers hook packages, loads their
`hook.py`, fires lifecycle events, and exposes discovery status to the
Tools/Settings UI.

## Purpose and Expected Behavior

- **`registry.py`** — `HookRegistry` scans **built-in** hook examples
  (`<repo>/hooks/`) then user hooks (`<config>/hooks/`); each hook is a
  directory with `hook.py` defining `on_<event>(context)` functions.
  `VALID_EVENTS = ("pre_tool_use", "post_tool_use", "user_prompt_submit",
  "post_response", "file_attach")`. Disabled names come from
  `cfg.hooks_disabled`; built-in name wins a clash; load errors are recorded
  on `discovered_hooks()` (`has_error`, `error_message`) without breaking
  other hooks.
- **`__init__.py`** — `get_hook_registry()` singleton and
  `fire_hook(event, context) -> dict`.

## Constraints and Invariants

- **Event names are a contract** (`VALID_EVENTS`); add a new event here and
  in every consumer, docs and tests. Hook files define matching
  `on_<event>` functions; missing functions are simply not registered.
- **Hooks must not crash the workbench:** registry catches module-load
  errors (recorded in `hook_info`); `fire_hook` isolates per-hook failures
  (log with context, continue). Never let a hook error corrupt main flow.
- **Context/return contract:**
  - `pre_tool_use`: `{tool_name, arguments, turn}` → can return
    `{"block": True, "reason": "..."}` to stop the call.
  - `post_tool_use`: `{tool_name, arguments, success, output, error, turn}`.
  - `user_prompt_submit`: `{text, images, mode}` → may return
    `{"block": True, "reason": ...}` or `{"modify": "..."}`.
  - `post_response`: `{response_text, tool_calls_count, mode}`.
  - `file_attach`: `{path, filename, extension, mime_type}` → `{"block": ...,
    "reason": ...}` or `{"text": "..."}` (or `block` for refusal).
- **User hooks live in the config dir, never in the repo**; built-in
  examples live under root `hooks/` (see `hooks/AGENTS.md`).
- **No secret logging** in hook diagnostics; exceptions reported with hook
  name and event.
- Keep hook loading stdlib-only (`importlib.util`), lazy where possible.

## Input/Output Expectations

`fire_hook(event, context)` returns a dict (merged/block/modify result, `{}`
when no hook acts); `get_hook_registry().discovered_hooks` returns metadata
for UI. Hook modules are plain Python with `on_<event>` functions.

## Documentation Reference

`README.md` §Hooks (and hooks section), `docs/hooks/` examples (e.g.
`file-attach-example`), `hooks/AGENTS.md` (built-in examples),
`freecad_ai/tools/AGENTS.md` (tool loop integration).

## Domain-Specific Rules for Agents

- Modify hooks with the registry at the boundary; never call hook files
  directly from UI/chat code — always via `fire_hook`.
- Tests live in `tests/unit/test_hooks*.py`; cover blocking/modifying,
  disabled hooks, load errors and built-in precedence.
- Keep the built-in example hook minimal and dependency-free.
