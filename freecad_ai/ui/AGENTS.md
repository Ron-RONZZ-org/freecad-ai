# AGENTS.md — ui Agent Instructions

## Summary

Qt user interface: the chat dock, message rendering, settings dialog and
shared settings pages, profile editor, legacy FreeCAD Preferences wrapper,
dialogs, icons, and the PySide2/PySide6 compatibility shim.

## Purpose and Expected Behavior

- **`compat.py`** — re-exports `QtWidgets`, `QtCore`, `QtGui` from PySide6
  (preferred) or PySide2 and `PYSIDE_VERSION`. Every other module imports Qt
  through this shim.
- **`chat_widget.py`** — `ChatDockWidget`: chat transcript (`QTextBrowser`),
  input box, attach strip, Plan/Act mode, viewport capture, dangerous-mode
  toggle, footer buttons (New Chat, Load, History, Save Log), worker
  `QThread` (`_LLMWorker`) for streaming/tool loops, tool execution on the
  main thread, compaction worker, streaming display helpers.
- **`message_view.py`** — Qt rich-text message renderers: Markdown prose
  is rendered with `QTextDocument.setMarkdown(..., MarkdownDialectGitHub)`
  (tables supported; raw HTML escaped; unsafe link schemes stripped), with
  custom code blocks, thinking/tool cards and `render_tool_summary`; theme
  palettes and `COPY_ICON_RESOURCE`. Markdown rendering per role honors
  `render_markdown_user` / `render_markdown_assistant`.
- **`settings_dialog.py`** — tabbed Settings frame (Global / Profile /
  Storage / Connect / MCP), footer with Export / Import / Restore default /
  Save / Cancel, profile veto check, size memory.
- **`settings_pages/`** — shared `SettingsPage` pages (`ProfilePage`,
  `UtilityPage`, `BehaviorPage`, `StoragePage`, `ToolsPage`,
  `McpConnectionPage`, `ConnectPage`) and `ProviderPage`/`StoragePage`
  Preferences wrappers; `base.py` defines the baseline/diff-only save
  contract.
- **`profile_editor.py`** — per-profile connection form (provider, API key,
  base URL, model, vision, compact-above, thinking).
- **`prefs_page.py`** — lazy FreeCAD Preferences page wrappers around the
  shared pages.
- **`icons.py`** — Lucide SVG loading and theme tinting; **`command_state.py`**
  — pushing checkmarks onto FreeCAD command actions; **`selection_panel.py`,
  `code_review_dialog.py`, `optimize_dialog.py`, `restore_dialog.py`** —
  supporting dialogs/panels.
- **`techdraw_dim_refresh.py`** — document observer + Qt timer installed by
  `InitGui.py`; after a document restore/activate it re-resolves stored
  `FCAIGeomSpec` signatures and enforces recompute of zero-valued
  `FCAIDim_*` dimensions once their projected view geometry is ready (FreeCAD
  evaluates dimensions before async TechDraw HLR finishes on load, so saved
  auto-dimensions otherwise read 0 until touched). `Invalid`/`Error`
  dimensions are skipped, unresolved stored signatures are not recomputed,
  and each view-geometry state is attempted at most `_MAX_ATTEMPTS` times so
  broken dimensions do not trigger a recompute loop.
- **`sandbox_confirm.py`** — explicit `QMessageBox` confirmation used by
  `chat_widget._execute_tool_call` and `code_review_dialog` when a tool result
  reports `sandbox_restore_failed`; only a Yes click approves skipping the
  sandbox pre-check for that document for the rest of the session.

## Constraints and Invariants

- **Qt imports only via `compat.py`; use flat enum style** for PySide2/6
  compatibility (`QtCore.Qt.Checked`, `QtWidgets.QFrame.NoFrame`). Do not
  import PySide2/PySide6 directly.
- **Settings pages:** `load()` records a baseline; `apply_to()` writes only
  changed fields (FreeCAD calls `saveSettings()` on every Preferences page).
  The five Settings tabs and Preferences share the same page widgets — do
  not duplicate fields. The ordered profile list is the fallback chain; the
  top entry is active/default; `ProfilePage` emits rename/delete/label
  signals so `UtilityPage` stays in sync.
- **Chat threading:** LLM/tool loops run in QThreads; UI updates happen via
  Qt signals (`_WORKER_SLOTS`, `_from_current_worker` guard). Never touch
  widgets from a worker thread; never destroy a running QThread (use the
  detach / keep-until-exit logic). FreeCAD tool calls run on the main thread
  unless the tool is `main_thread=False`.
- **Streaming refresh must stay responsive:** throttle the timer (never
  restart it per token), don't call `setTextCursor` during refresh, skip
  refresh while the pointer/scrollbar is held or the view is scrolled up,
  skip unchanged live-turn snapshots, back off the interval when a render is
  slow, and keep earlier tool folds working during streaming. Token/thinking
  deltas are coalesced briefly in the worker (`_emit_worker_stream_delta`)
  before crossing Qt's queued-signal boundary. Long main-thread tools report
  progress through `tools.progress.report_progress`; `_execute_tool_call`
  installs the callback and `_on_tool_progress` updates the live tool card.
  New Chat / Load are disabled while a turn runs.
- **Translations:** every user-facing string uses
  `translate("<Context>", "<literal>")` (contexts: `SettingsDialog`,
  `ChatDockWidget`, `MessageView`, etc.); no variables/conditionals inside
  `translate()`; regenerate translations on string changes.
- **Icons:** use `freecad_ai/ui/icons.py` (`themed_icon`, `tinted_pixmap`)
  and bundled Lucide SVGs with the ISC licence file; register the copy
  document resource via `_register_message_icons()`; no hand-drawn glyphs.
- **Config mutations go through `save_current_config()` +
  `notify_config_changed()`** so the chat dock listener refreshes; settings
  dialog Save only writes changed pages.
- **Importing `prefs_page.py` must build no Qt widgets** (InitGui imports it
  at FreeCAD startup); keep Qt-heavy imports inside methods.

## Input/Output Expectations

Widgets expose Qt signals/slots and page contracts (`load`, `is_dirty`,
`apply_to`, `after_save`, `view_label`). Renderers return HTML strings for
`QTextBrowser`; anchor schemes (`toggle:`, `copymsg:`, `copy:`, `execute:`,
`replay:`, `image:`) are handled in `_handle_anchor_click`. Dialog actions
return bool/state or show `QMessageBox` feedback; errors are specific.

## Documentation Reference

`README.md` §Usage, `freecad_ai/AGENTS.md` (config),
`freecad_ai/ui/settings_pages/base.py` docstring, widget tests in
`tests/unit/test_*_page.py`, `test_chat_streaming_ui.py`,
`test_settings_dialog_*.py`.

## Domain-Specific Rules for Agents

- New UI features need tests: offscreen Qt page/widget unit tests, and E2E
  flows where applicable (see `tests/AGENTS.md`). Keep GUI tests runnable
  without FreeCAD where possible; Qt tests need PySide inside FreeCAD's
  Python.
- Preserve `QTextBrowser` scroll position unless the user is at the bottom;
  never block the GUI thread with network/disk waits.
- When adding a new dialog, keep strings translatable and use existing
  `QMessageBox` button conventions; update README/CHANGELOG.
