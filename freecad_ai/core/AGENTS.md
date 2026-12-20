# AGENTS.md — core Agent Instructions

## Summary

FreeCAD-independent domain logic of the workbench: code execution safety,
conversation state, system prompt construction, the agentic loop helpers,
headless subprocess execution, recovery backups and replay.

## Purpose and Expected Behavior

- **`executor.py`** — extracts Python blocks from responses and executes them
  in FreeCAD with four safety layers: static validation (blocked patterns),
  headless subprocess sandbox pre-check (fresh process in its own process
  group, copy of the active document, console-error attribution via begin/end
  markers), undo transactions, and automatic pre-execution document backup.
  The harness writes a ready marker after `openDocument` + baseline recompute;
  a timeout before it is reported as a restore hang (restore budget capped at
  `_SANDBOX_RESTORE_TIMEOUT`) instead of a code timeout. Before opening the
  copy it disables TechDraw's automatic page update in the child process
  (`GlobalUpdateDrawings`/`AllowPageOverride` false, never written to
  `user.cfg`), so a `KeepUpdated` page does not run synchronous HLR during
  restore. `wait_hook` pumps Qt events from the GUI handler while the child
  runs.
- **`sandbox_skips.py`** — session-only per-document policy: remembers a
  restore failure (keyed by resolved file path / unsaved name + revision) so
  later `execute_code` calls fail fast, and stores explicit user approval to
  skip only the sandbox pre-check for that document. Never persisted; never
  approved automatically by a model-facing tool.
- **`headless.py`** — runs Python in a separate FreeCAD console process on a
  copy of the active document (`execute_code_headless`, `main_thread=False`);
  returns status/stdout/stderr/run folder, prunes old run folders
  (`KEEP_RUNS`), caps output (`OUTPUT_CAP`).
- **`dangerous_mode.py`** — session-armed (`arm`/`disarm`, never persisted) or
  hand-edited `dangerous_skip_safety` mode; `active` is the single source of
  truth checked at execution edges.
- **`loop_control.py`** — pure helpers for the tool loop: `should_continue_loop`
  (0 = endless, interruption always stops), `resolve_turn_outcome`
  (precedence **stopped > truncated > continue > done**),
  `ToolLoopGuard` (doom-loop fingerprint of repeated identical calls, first
  repeat warns, Nth stops; reset only by dedicated mutating tools), and
  `reasoning_to_persist` (keep what the provider was shown; stripped on
  Gemma/strip rule and always blank for Anthropic's signed blocks; caching
  forces preservation).
- **`conversation.py`** — provider-neutral message history (`user`,
  `assistant` with `tool_calls`, `tool_result`, system messages stored as
  `[System] …` user messages), `get_messages_for_api` conversion per API
  style, compaction, prompt-cache key (`conversation_id`), and persistence
  through the resolved `conversations_dir()` (retention via
  `prune_oldest_files`). `migrate_conversations(old_dir, new_dir)` moves
  saved JSON files on a chat-history path change, renaming destination
  collisions with `_1`, `_2`, … and reporting failed moves without
  overwriting existing files.
- **`system_prompt.py` / `tool_guidance.py`** — build Plan/Act prompts and
  shared tool rules (the same `TOOL_GUIDANCE` is sent to the MCP server's
  external agents; keep it FreeCAD-tool-aware).
- **`context.py` / `context_budget.py` / `staleness.py`** — document state
  inspector, fixed-prompt-size warning (`fixed_part_warning`), and warnings
  when loaded code/tools are stale versus files on disk.
- **`backups.py` / `replay.py` / `references.py` / `input_history.py` /
  `active_document.py` / `fem.py`** — snapshot listing/restoration by copy,
  replay of transcript snippets with headless pre-check, `@` selection
  reference formatting, shell-like input history, GUI/app active-document
  alignment, and FEM solve building blocks.

## Constraints and Invariants

- **Never weaken execution safety silently.** Static validation, sandbox
  pre-check, undo transaction and backup are the four layers; dangerous mode
  must remain the only bypass, and no code may write
  `dangerous_skip_safety: true` into config from the GUI.
- **Per-document sandbox skips need explicit user confirmation** through the
  GUI (`ui/sandbox_confirm.py`); `sandbox_skips.approve_skip` is called only
  after that dialog returns Yes. A skipped pre-check still runs static
  validation, the execution timeout, undo and auto-save, and its result must
  announce `sandbox_skipped` (never silent).
- **The sandbox pre-check must not touch the live document.** It runs a
  headless copy; console error attribution must use the marker protocol and
  baseline diff (a pre-existing document error must not be blamed on the
  code).
- **Tool-loop precedence is fixed:** interruption > truncation > continue >
  done. A truncated turn must not execute half-formed tool calls.
- **Prompt-cache stability:** the system prompt prefix must stay byte-stable
  across turns. Do not put volatile document state ahead of the cached
  prefix; use `build_document_context_block` on the last user turn when
  `optimize_prompt_caching` is on. Stored reasoning must match what the
  provider saw (`reasoning_to_persist`).
- **Conversation files are JSON** in `conversations_dir()`, pruned by
  configured retention. Never bypass `Conversation.save()`/`load()`.
- **No Qt / PySide imports in core modules.** They must import cleanly in
  plain Python and in FreeCAD console mode; optional `FreeCAD`/`FreeCADGui`
  imports stay inside functions.
- **Headless children must use `utils/proc.py` helpers** so Windows does not
  open consoles and AppImage grandchildren get their own process group.

## Input/Output Expectations

Functions return dataclasses (`ExecutionResult`, `HeadlessRun`,
`Snapshot`, `ReplayOutcome`, `ToolLoopGuard` decisions) or strings; failures
carry specific error messages rather than swallowing exceptions. Inputs are
message lists/dicts in the internal provider-neutral format plus config
objects.

## Documentation Reference

`README.md` §Usage / §Plan Mode / §Act Mode / §Session Resume,
`docs/specs/` (historical designs), `freecad_ai/tools/AGENTS.md`.

## Domain-Specific Rules for Agents

- Tests for these modules live in `tests/unit/` and must not require FreeCAD;
  mock FreeCAD imports at the boundary. Integration tests in
  `tests/integration/` exercise real FreeCAD behaviour.
- When changing prompt text, check tests pinning prompt-cache bytes
  (`test_prompt_cache_prefix.py`) and the shared `TOOL_GUIDANCE` consumers.
- When changing conversation/compaction/persistence, update
  `tests/unit/test_conversation.py` and migration-sensitive tests.
