# AGENTS.md — Project built-in hooks Agent Instructions

## Summary

Repository-level **built-in hook examples** that ship with the workbench:
directories under `hooks/<name>/hook.py`, discovered by
`freecad_ai/hooks/registry.py` before user hooks.

## Purpose and Expected Behavior

- Each subdirectory is a hook package with a `hook.py` defining any of
  `on_pre_tool_use`, `on_post_tool_use`, `on_user_prompt_submit`,
  `on_post_response`, `on_file_attach`.
- Currently `log-tool-calls/` logs tool call outcomes to the Report view via
  Python logging (`on_post_tool_use`).
- User hooks live in `<config dir>/hooks/`; built-in hooks win a name clash
  and can be disabled through `config.json` `hooks_disabled`.

## Constraints and Invariants

- **Keep example hooks minimal, stdlib-only and side-effect free** (logging /
  documentation value only). A hook must never raise into the main flow or
  write config/network.
- Event names and context/return shapes are defined in
  `freecad_ai/hooks/AGENTS.md`; keep them in sync.
- No secrets in hook code/comments; diagnostics log hook/event names only.
- Hook directories need `hook.py`; discovery ignores other files.

## Input/Output Expectations

`hook.py` exposes `on_<event>(context)` functions taking the event context
dict; return `{}`/None (or a block/modify dict according to the event).

## Documentation Reference

`freecad_ai/hooks/AGENTS.md`, `docs/hooks/` (e.g. `file-attach-example`),
`README.md` §Hooks / §File Attachments.

## Domain-Specific Rules for Agents

- Adding a built-in hook means a new directory + `hook.py`, doc mention and
  tests (registry discovery/disabled/error handling).
- Do not put user-specific or environment-specific logic here; those belong
  in user hooks outside the repo.
