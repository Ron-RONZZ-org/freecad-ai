# AGENTS.md — Root Project Rules for FreeCAD AI

This is the canonical, repo-wide instruction file for AI agents working on
**FreeCAD AI**.

## Hierarchical Context Model

Agents **must** follow this rule:

> When working inside a directory, load the nearest `AGENTS.md` file and merge it with parent `AGENTS.md` files up to root.
> Local rules override global rules.

Context resolution order (highest priority first):
1. `AGENTS.md` in module directories — module-specific context (e.g.
   `freecad_ai/ui/AGENTS.md`, `freecad_ai/core/AGENTS.md`)
2. `AGENTS.md` in current working directory (if present)
3. Root `AGENTS.md` — global project rules

> Note: the workbench's own **user-project** `AGENTS.md` feature
> (`freecad_ai/extensions/agents_md.py`) loads instruction files for the
> FreeCAD *document* being modelled, not this repository. Do not confuse the
> two.

---
## Project Overview

**FreeCAD AI** is a FreeCAD workbench that adds an AI assistant to FreeCAD
1.0+: a chat dock with streaming responses, **Plan** (code review/execute) and
**Act** (structured tool calling) modes, skills, hooks, user tools, MCP
client/server support, and connection profiles.

This clone (`ronzz-org/freecad-ai`) is a fork with additional features
(connection profiles, fallback, MCP modern-era server, settings refactor,
icons, etc.). Forgejo (`forgejo.ronzz.org`) is the source of truth; the GitHub
mirror (`Ron-RONZZ-org/freecad-ai`) is read-only and auto-synced by Forgejo
for GitHub Actions CI.

---

## Language and Naming Conventions

- **Python 3.11+** (package declares 3.11+; the FreeCAD addon metadata allows
  3.10 at runtime).
- **Identifiers and comments in plain English**; snake_case functions and
  variables, PascalCase classes.
- **No external runtime dependencies** — stdlib only (`urllib`, `json`,
  `ssl`, `threading`, `subprocess`, …).
- **Qt imports always go through `freecad_ai/ui/compat.py`** (`QtWidgets`,
  `QtCore`, `QtGui`), never direct `PySide2`/`PySide6` imports. Use the flat
  enum form (`QtCore.Qt.Checked`, `QMessageBox.Yes`, `QtWidgets.QFrame.NoFrame`)
  so both PySide2 and PySide6 work.
- **UI strings** go through `translate("Context", "literal")`
  (`freecad_ai/i18n.py`); the context is the module name (e.g.
  `"SettingsDialog"`, `"ChatDockWidget"`, `"MessageView"`). Use
  `QT_TRANSLATE_NOOP` only for strings resolved in a loop.
- Error messages must be specific and actionable; define custom error classes
  (e.g. `LLMError`, `ConfigIOError`, `SecretSourceError`) instead of generic
  exceptions or silent fallbacks.

---

## Tech Stack

- **Language:** Python (stdlib only for shipped code)
- **Host application:** FreeCAD 1.0+ (`freecad_ai/` imported by `Init.py` /
  `InitGui.py`; bundled PySide6 or PySide2)
- **UI:** Qt Widgets via `freecad_ai/ui/compat.py`; translations via
  `translations/` (Qt `.ts`/`.qm`)
- **Persistence:** JSON `config.json` (0600) in the FreeCAD user config dir
  (`FREECAD_AI_CONFIG_DIR` overrides); conversations in the chat history
  directory; logs/backups/skills/hooks/user-tools under the config dir
- **LLM transport:** stdlib HTTP/SSE (`freecad_ai/llm/client.py`)
- **MCP:** stdlib JSON-RPC over STDIO and Streamable HTTP/SSE, dual protocol
  eras (`freecad_ai/mcp/`)
- **Tests:** pytest (`tests/unit/` no FreeCAD needed; `tests/integration/`
  needs a FreeCAD AppImage)

---

## Dependency management

The workbench **ships with no third-party Python dependencies**. Do not add
a runtime dependency unless it is unavoidable; prefer the standard library and
the PySide modules bundled with FreeCAD. Development-only tooling is `pytest`
(CI installs only pytest on Python 3.12). Integration tests run against a
FreeCAD AppImage.

---

## Coding Guidelines

1. **Keep the stdlib-only rule.** Shipped code under `freecad_ai/` and
   `InitGui.py` must not import third-party packages. PySide goes through
   `freecad_ai/ui/compat.py`. Keep heavy Qt imports lazy in modules imported at
   FreeCAD startup (e.g. `prefs_page.py` must not build Qt widgets at import).
2. **Configuration is centralised in `freecad_ai/config.py`.** Add fields to
   `AppConfig`, persist via `save_current_config()`, and migrate old JSON in
   `AppConfig.from_dict()` (unknown keys are dropped, malformed values degrade
   in place, never discard the whole config). Never write `config.json`
   directly; keep it 0600. `config_io.py` handles credential-stripped
   export/import and restore-default; exports never contain credentials.
3. **Settings pages are shared.** `freecad_ai/ui/settings_pages/*` are
   `SettingsPage` widgets whose `load()` records a baseline and whose
   `apply_to()` writes **only changed fields**. They are hosted by both
   `SettingsDialog` (Global / Profile / Connect / MCP tabs) and
   Edit → Preferences (`prefs_page.py`). Do not duplicate settings widgets
   between the two windows. The ordered profile list is the fallback chain:
   the top entry is the default (`active_profile`), and old
   `fallback_profiles` migrate into that order.
4. **Tool safety is layered.** Code execution goes through
   `freecad_ai/core/executor.py` (static validation, headless sandbox
   pre-check, undo transaction, document backup). Dangerous mode
   (`core/dangerous_mode.py`) is armed for the session only and never written
   to config; `dangerous_skip_safety: true` is a hand-edit escape hatch.
   Never silently weaken a safety check. Tools are registered in
   `freecad_ai/tools/` (see `tools/setup.py`); mark mutating tools/categories
   correctly (`is_mutating_tool`) and declare `main_thread=False` only when a
   handler touches FreeCAD through `executor_utils.run_on_main`.
5. **Respect Qt threading.** LLM requests run in a `QThread`
   (`chat_widget.py`); results reach the UI through Qt signals. FreeCAD's C++
   layer is not thread-safe: tools run on the main thread by default. Never
   update widgets from a worker thread; never destroy a running `QThread`
   (detach/keep-until-exit pattern in `chat_widget.py`).
6. **Translations use literal strings.** `pylupdate5` extracts string literals
   only — `translate("Context", "text")` and
   `QT_TRANSLATE_NOOP("Context", "text")` need literals; never pass a variable
   or a conditional expression to `translate()`. After changing translatable
   strings, run `translations/update_translations.sh`.
7. **Icons and assets.** UI icons come from the bundled Lucide SVG set under
   `resources/icons/lucide/` (ISC licence; keep `LICENSE` alongside any added
   icon) and are loaded/tinted via `freecad_ai/ui/icons.py`; do not hand-draw
   glyphs in HTML. The icons directory is registered with FreeCAD in
   `InitGui.py`.
8. **MCP is dual-era and secure by default.** `freecad_ai/mcp/server.py`
   answers both the legacy handshake era and the stateless 2026-07-28 modern
   era; protocol constants live in `mcp/protocol.py` (never hard-code version
   literals elsewhere). The built-in server is unauthenticated unless a bearer
   token is configured; keep the loopback default, the Host-header allowlist
   (no `*`) and the startup warning intact. Env vars override config for
   `MCP_HOST` / `MCP_PORT` / `MCP_ALLOWED_HOSTS` / `MCP_AUTH_TOKEN`.
9. **Credentials.** Never paste or log API keys, tokens or secrets. Secret
   sources (`file:/path`, `cmd:command`) are resolved by
   `utils/secret_source.py`; config JSON is 0600; `config_io.py` strips
   credentials on export. Docs/comments reference the storage location, never
   the value.
10. **Keep the UI responsive.** Long operations run off the GUI thread or are
    cooperative; the chat streaming refresh is throttled and must not fight
    the user's scrolling/clicking (see `freecad_ai/ui/AGENTS.md`).

## Documentation Standards

- **Every module directory must have an `AGENTS.md`** (see the table below);
  update it when the module's interface, invariants or file layout change.
- **User-facing behaviour** is documented in `README.md`; release notes go in
  `CHANGELOG.md` under `## [Unreleased]` in Keep a Changelog style
  (`Added`, `Changed`, `Fixed`).
- **`docs/specs/` and `docs/superpowers/`** hold historical design docs and
  implementation plans — they are context, not live contracts; the code and
  module `AGENTS.md` are authoritative.
- **`Resources/Documents/Overview.md`** is the short workbench overview shown
  inside FreeCAD; `README.md` is the GitHub-facing documentation.
- Every command/tool/hook/skill format change must update the relevant
  `AGENTS.md`, `README.md` and `CHANGELOG.md` in the same commit.

---

## Commit Message Format

Use [Conventional Commits](https://www.conventionalcommits.org/):
- `feat:`, `fix:`, `docs:`, `chore:`, `test:`, `refactor:`, `ui:` (UI changes)

- One logical concern per commit; mention relevant issues (`#N`) in the
  subject/body.
- Work in a feature branch (use a git worktree; never switch branches or stash
  in the shared main checkout). **Push to Forgejo `origin` only** — the GitHub
  mirror is auto-synced by Forgejo and rejects direct pushes; do not push to
  it.

---

## Testing Requirements

### Test Framework & Execution

| Aspect | Convention |
|--------|-----------|
| Framework | `pytest` (dev-only dependency) |
| Run all unit tests | `pytest tests/unit/ -q` (from repo root) |
| Run single test file | `pytest tests/unit/test_foo.py -v` |
| Run integration tests | `pytest tests/integration/ -m integration` (needs FreeCAD AppImage) |
| Test directories | `tests/unit/` (no FreeCAD needed), `tests/integration/` (`integration` marker) |
| CI | GitHub mirror `ci.yml` runs non-GUI unit tests on Python 3.12 (Qt/GUI test files are excluded) |

### Testing Principles

1. **Unit tests must not need FreeCAD.** `tests/unit/` runs with plain Python +
   pytest; `tests/conftest.py` sandboxes `FREECAD_AI_CONFIG_DIR` per run and
   resets the config singleton between tests. Never touch the user's real
   FreeCAD config.
2. **Qt/GUI unit tests** need PySide2/PySide6 (available inside FreeCAD's
   bundled Python, e.g. `QT_QPA_PLATFORM=offscreen freecad -c script.py` with
   pytest on `sys.path`); they are skipped when Qt is unavailable and excluded
   from GitHub CI.
3. **Integration tests** find a FreeCAD AppImage in `~/bin` (or
   `FREECAD_APPIMAGE_DIR`); `FREECAD_APPIMAGE=/path/FreeCAD.AppImage` picks
   one explicitly. The matrix runner is
   `python -m tests.integration.freecad_matrix`.
4. **Every bug fix needs a regression test** that would have failed before the
   fix; write it first when practical. Keep tests passing — fix the code, not
   the test. Separate pre-existing failures from regressions.
5. **Test through the user-facing layer where it matters:** tool handlers
   through `ToolRegistry`, settings through the real page widgets, chat UI
   through offscreen Qt. Do not test only backend helpers.
6. **Console errors in Qt/browser tests are real bugs** — fix the underlying
   exception even if the assertion passed.

---

## What to Avoid

- Do not add third-party runtime dependencies or network calls in unit tests.
- Do not import PySide2/PySide6 directly; use `ui/compat.py`.
- Do not write settings directly to `config.json` or hard-code config paths.
- Do not weaken executor safety layers or store secrets in configs/logs/docs.
- Do not hand-draw icon glyphs in HTML; use bundled icon assets with licence.
- Do not push to the GitHub mirror; Forgejo `origin` only.
- Do not edit `translations/*.qm` by hand or pass non-literal strings to
  `translate()`.

---

## Module-Level AGENTS Files

The following module-specific AGENTS files are located in their respective
directories:

| Module | AGENTS File | Documentation |
|---|---|---|
| Package root (`freecad_ai/`) | `freecad_ai/AGENTS.md` | `README.md` §Configuration, `CHANGELOG.md` |
| Core (`freecad_ai/core/`) | `freecad_ai/core/AGENTS.md` | `docs/specs/`, `README.md` |
| LLM (`freecad_ai/llm/`) | `freecad_ai/llm/AGENTS.md` | `README.md` §Supported Providers / Connection profiles |
| Tools (`freecad_ai/tools/`) | `freecad_ai/tools/AGENTS.md` | `README.md` §Available Tools |
| UI (`freecad_ai/ui/`) | `freecad_ai/ui/AGENTS.md` | `README.md` §Usage, widget tests |
| Settings pages (`freecad_ai/ui/settings_pages/`) | `freecad_ai/ui/settings_pages/AGENTS.md` | `freecad_ai/ui/AGENTS.md`, settings tests |
| MCP (`freecad_ai/mcp/`) | `freecad_ai/mcp/AGENTS.md` | `docs/superpowers/specs/*mcp*`, `README.md` §MCP |
| Extensions (`freecad_ai/extensions/`) | `freecad_ai/extensions/AGENTS.md` | `README.md` §Skills / User Extension Tools |
| Hooks (`freecad_ai/hooks/`) | `freecad_ai/hooks/AGENTS.md` | `docs/hooks/`, `README.md` §Hooks |
| Utils (`freecad_ai/utils/`) | `freecad_ai/utils/AGENTS.md` | module docstrings |
| Built-in skills (`skills/`) | `skills/AGENTS.md` | `CONTRIBUTING.md` §New Skills |
| Built-in hook examples (`hooks/`) | `hooks/AGENTS.md` | `freecad_ai/hooks/AGENTS.md`, `docs/hooks/` |
| Tests (`tests/`) | `tests/AGENTS.md` | `CONTRIBUTING.md` §Testing |
| Resources & icons (`resources/`) | `resources/AGENTS.md` | `README.md` §License |
| Workbench documents (`Resources/`) | `Resources/AGENTS.md` | `Resources/Documents/Overview.md` |
| Translations (`translations/`) | `translations/AGENTS.md` | `translations/update_translations.sh` |
| Docs & specs (`docs/`) | `docs/AGENTS.md` | `docs/specs/`, `docs/superpowers/` |

(Update this table when a module directory is added or renamed.)

---

## Dependency and Inheritance Map

```
Root AGENTS.md (global project rules)
    │
    ├── freecad_ai/AGENTS.md            (config, paths, i18n, config_io)
    ├── freecad_ai/core/AGENTS.md       (executor, conversations, loop control, headless)
    │   ├── freecad_ai/llm/AGENTS.md    (client, providers, fallback)
    │   ├── freecad_ai/tools/AGENTS.md  (registry, handlers, reranker, FEM, drawing)
    │   ├── freecad_ai/ui/AGENTS.md     (chat dock, settings pages, dialogs, icons)
    │   │   └── freecad_ai/ui/settings_pages/AGENTS.md (shared settings pages)
    │   ├── freecad_ai/mcp/AGENTS.md    (MCP client/server/protocol/transport)
    │   ├── freecad_ai/extensions/AGENTS.md (skills, user tools, AGENTS.md loader)
    │   ├── freecad_ai/hooks/AGENTS.md  (hook registry and events)
    │   └── freecad_ai/utils/AGENTS.md  (secret source, viewport, process helpers)
    ├── skills/AGENTS.md                (built-in skills format)
    ├── hooks/AGENTS.md                 (built-in hook examples)
    ├── tests/AGENTS.md                 (unit/integration test conventions)
    ├── resources/AGENTS.md             (icons, Lucide licence, overview assets)
    ├── Resources/AGENTS.md             (FreeCAD workbench documents)
    ├── translations/AGENTS.md          (Qt translation workflow)
    └── docs/AGENTS.md                  (specs/plans/hook docs)
```

Local rules override global rules. Module-level files focus on
domain-specific behaviour, constraints and invariants.
