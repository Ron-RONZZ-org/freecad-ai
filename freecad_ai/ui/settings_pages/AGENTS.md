# AGENTS.md — settings_pages Agent Instructions

## Summary

Shared settings page widgets (`SettingsPage` subclasses) hosted by both the
tabbed Settings dialog and Edit → Preferences → FreeCAD AI. Each page owns a
slice of `config.json` and saves only the fields the user changed.

## Purpose and Expected Behavior

- **`base.py`** — `SettingsPage`: `load(cfg, label=None)` shows config and
  records a deep-copied baseline; `apply_to(cfg)` writes only changed fields;
  `is_dirty()`, `after_save(cfg)`, `view_label()`, and the
  `closeHostRequested(bool)` signal for pages that open an external editor.
- **`profile_page.py`** — ordered profile list (also the fallback chain; top
  entry = default/active profile), context menu Rename/Duplicate/Delete/Set
  as default, `+ − ↑ ↓` buttons, per-profile editor
  (`ProfileEditor`), Model Parameters table, Test Connection probe;
  signals `profileRenamed`, `profileDeleted`, `profileLabelsChanged`.
- **`utility_page.py`** — global Utility models routing (context compaction,
  skill evaluation, tool optimisation, tool reranking) + Test Reranker.
- **`behavior_page.py`** — Limits, Behavior (incl. viewport capture),
  Display (Render markdown: User message / Model response; both default on),
  System Prompt.
- **`storage_page.py`** — Path (chat history, export and session-log paths)
  and Retention policy (conversation/session-log/backup keep counts and age
  limit). Saving a changed chat-history path moves existing conversation
  files (collision suffixes `_1`, `_2`, …) and reports moved/renamed/failed
  counts.
- **`tools_page.py`** — Tool Reranking, User Tools, Skills, Hooks, Editor;
  editor fallback via `closeHostRequested` / `host_can_close`.
- **`mcp_page.py`** — `McpConnectionPage` (MCP Servers list + Built-in MCP
  Server fields, emits `serverFieldsChanged`) and the Preferences wrapper
  `McpPage` combining it with `ConnectPage`.
- **`connect_page.py`** — **Connect an external agent** box (`mcp_agent_recipes`
  templates; reads host/port/token from MCP page; token sources shown as
  placeholders, never runs `cmd:` while typing).
- **`provider_page.py`** — Preferences Provider page composition: ProfilePage + UtilityPage.

## Constraints and Invariants

- **Baseline / diff-only writes are mandatory.** FreeCAD calls `saveSettings()`
  on every Preferences page in turn; a page that writes all its fields would
  undo edits saved by an earlier page. A failed load leaves the baseline
  `None` → page writes nothing.
- **Same pages in both windows:** do not fork widgets or duplicate field
  logic between `SettingsDialog` and `prefs_page.py`; Preferences must stay
  importable without constructing Qt widgets.
- **Profile ordering invariant:** `profiles` dict order = fallback chain,
  first key = `active_profile`. `ProfilePage.load/apply_to` must preserve
  order; rename/delete cascade into `UtilityPage` via signals (wired in the
  host dialog/wrapper).
- **Settings strings keep the `"SettingsDialog"` translation context**
  (`translate("SettingsDialog", "literal")`; loop labels `QT_TRANSLATE_NOOP`).
- **Provider switch (#10):** a provider preset's `default_rerank` applies at
  save time only while the live config still has `rerank_method == "off"` and
  `rerank_top_n == 15`; ToolsPage writes its explicit rerank pair together so
  save order between pages does not matter.
- **Test Connection / Test Reranker** run on background `QThread`s parented to
  the application (not the page) so closing the window while probing cannot
  destroy a running thread; probes take all inputs as arguments (never stage
  edits in the live config) and label results with the profile probed.
- **MCP server fields:** `serverFieldsChanged` keeps Connect tab's URL/header/
  config live; `McpConnectionPage._parse_server_address` /
  `_parse_allowed_hosts` fall back to defaults rather than raising, dropping
  `*` from allowed hosts.
- **No secrets in exports/UI logs;** Test Connection uses the profile's
  `api_key` or `provider_keys` fallback, never writes the live config.

## Input/Output Expectations

Pages implement the `SettingsPage` contract; signals carry profile labels or
server field strings; probes emit `busyChanged(bool)` and populate status
labels. `load`/`apply_to` operate on `AppConfig` (no config file access).

## Documentation Reference

`freecad_ai/ui/AGENTS.md`, `freecad_ai/AGENTS.md`,
`tests/unit/test_settings_dialog_*.py`, `test_profile_selector.py`,
`test_provider_section.py`, `test_mcp_page.py`, `test_behavior_page.py`,
`test_tools_page.py`.

## Domain-Specific Rules for Agents

- New settings fields go in the right page's `_show`/`_values` with a
  migration-safe config default; add tests for untouched-load clean,
  changed-field write, and cross-page save order if relevant.
- Chat-history migration runs in `StoragePage.after_save` comparing the
  loaded raw `chat_history_dir` against the saved one through
  `conversations_dir_for` / `conversations_dir`; call
  `core.conversation.migrate_conversations` (never overwrite collisions).
- Keep the Settings screenshot tripwire (`test_settings_dialog_screenshots.py`)
  updated when widgets change, retaking per-tab screenshots.
