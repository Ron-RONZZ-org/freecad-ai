# AGENTS.md — freecad_ai Agent Instructions

## Summary

Top-level package of the FreeCAD AI workbench: configuration, paths,
translation helpers, settings import/export, and agent command templates.
Most other modules live in subpackages with their own `AGENTS.md`.

## Purpose and Expected Behavior

- **`config.py`** — resolves `CONFIG_DIR` (precedence: `FREECAD_AI_CONFIG_DIR`
  → FreeCAD user config dir `FreeCADAI/` → legacy `~/.config/FreeCAD/FreeCADAI/`),
  defines `AppConfig` (`profiles` ordered as fallback chain with the active
  profile first, `active_profile`, `utility_profiles`, `provider_keys`,
  `mcp_*` settings, retention, behavior/tool flags), loads/saves
  `config.json`, migrates legacy parameter-store and flat-provider configs,
  and provides `get_config()`, `save_current_config()`,
  `add_config_listener()` / `notify_config_changed()`.
  `conversations_dir()` / `conversations_dir_for()` resolve the chat history
  path override (`chat_history_dir`, empty = `CONVERSATIONS_DIR`);
  `session_logs_dir()` (empty = `LOGS_DIR`) and `exports_dir()` (empty =
  `EXPORTS_DIR`) resolve their overrides, and `resolve_export_path()` honors
  absolute export paths while joining relative/bare ones under `exports_dir()`.
  Display fields `render_markdown_user` / `render_markdown_assistant`
  default on.
- **`config_io.py`** — `export_settings`/`write_settings_export` (credential-
  stripped JSON, 0600, atomic), `import_settings` (replaces settings from an
  export, keeps local credentials), `reset_settings` (factory defaults while
  preserving LLM profile connections and MCP connection settings),
  `apply_settings` (in-place copy onto the live singleton).
- **`paths.py`** — workbench directory, icon dir/paths, translations path
  (used by `InitGui.py`, which FreeCAD `exec`s so module-level closures are
  unreliable).
- **`i18n.py`** — `translate(context, text)` and `QT_TRANSLATE_NOOP`; loads
  the Qt translator from `translations/` when available.
- **`agent_recipes.py`** — default/valid agent command templates shown in the
  Connect tab (`mcp_agent_recipes`), including backup-on-reset.
- **`__init__.py`** — `__version__` and `LOADED_AT` (used by
  `core/staleness.py` to warn when source on disk changes under a running
  session).

## Constraints and Invariants

- **Config writes are atomic and private:** `save_config` serialises first,
  writes a temp file with mode `0600`, fsyncs, then `os.replace`s. Never open
  `config.json` directly for writing; never truncate it.
- **Tolerant loading:** `AppConfig.from_dict` drops unknown keys, degrades
  malformed profile entries in place, migrates legacy `provider`,
  `model_params`/`rerank_llm_*` and legacy `fallback_profiles` (into profile
  ordering: active, then old fallback entries, then the rest). A broken
  JSON file must not be overwritten with defaults.
- **Profile invariant:** `profiles` is non-empty, `active_profile` is a valid
  key and is always the first entry; list order is the fallback chain
  (`llm/fallback.py`). `_ensure_profile()` enforces this.
- **Listeners:** config changes are announced with `notify_config_changed()`;
  the chat panel refreshes from its listener rather than after dialogs close.
  Keep listeners removable (`remove_config_listener`) and safe when their Qt
  object was deleted.
- **No secrets in logs/docs.** Config may hold API keys and the MCP bearer
  token; `config_io` strips profile `api_key`, `provider_keys`,
  `mcp_server_auth_token`, the legacy reranker key and the legacy `provider`
  mirror on export. `secret_source.py` resolves `file:`/`cmd:` references.
- **Paths are resolved once at import time** (`CONFIG_DIR`, etc.) except for
  the `conversations_dir()` resolver (reads the live config so the setting
  applies without restart); tests sandbox paths with `FREECAD_AI_CONFIG_DIR`.

## Input/Output Expectations

`get_config()` returns the process-wide `AppConfig` singleton; loaders/savers
raise `OSError` on I/O failures (some callers log and continue at startup).
`config_io` raises `ConfigIOError` for unreadable/invalid exports.
`conversations_dir(cfg=None)` returns an absolute expanded path.

## Documentation Reference

`README.md` §Configuration / §Connection profiles, `CHANGELOG.md`,
`freecad_ai/llm/AGENTS.md` (profiles/fallback), `freecad_ai/ui/AGENTS.md`
(settings pages).

## Domain-Specific Rules for Agents

- Add new config fields to `AppConfig` and update `from_dict` migration when
  old shapes matter; keep defaults backward compatible.
- Write only changed settings from UI pages; never overwrite unrelated config
  fields on save.
- Do not add third-party dependencies; keep this module importable in plain
  Python (FreeCAD imports must stay lazy inside try/except where needed).
- When changing config paths or migration, update
  `tests/unit/test_config.py`, `tests/unit/test_config_io.py` and the wiki
  runbook references (see root `AGENTS.md`).
