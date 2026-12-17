# AGENTS.md — tests Agent Instructions

## Summary

Pytest suites for the workbench: `tests/unit/` (no FreeCAD required) and
`tests/integration/` (FreeCAD AppImage, `integration` marker).

## Purpose and Expected Behavior

- **`tests/unit/`** — ~160 test modules covering config, llm client,
  executor safety, tools, skills/hooks, MCP protocol/transport, UI (Qt
  offscreen), settings pages, etc. `tests/conftest.py` sets
  `FREECAD_AI_CONFIG_DIR` to a temp sandbox at import time (so the real
  user config is never touched) and resets the config singleton/listeners
  after each test; `tmp_config_dir` redirects config/conversation paths to
  `tmp_path`.
- **`tests/integration/`** — runs scripts in a FreeCAD AppImage console
  process (`conftest.py` fixtures `run_freecad_script` / `FREECAD_CMD`),
  found via `FREECAD_APPIMAGE`, `FREECAD_APPIMAGE_DIR`, or `~/bin`.
  `freecad_matrix.py` runs across supported/pro-release versions
  (`python -m tests.integration.freecad_matrix`, `--list` to list picks).
- **CI** — `.github/workflows/ci.yml` runs the non-GUI unit suite on Python
  3.12 on the GitHub mirror, excluding files that import `freecad_ai.ui`,
  `PySide`, or `ui.compat`.

## Constraints and Invariants

- **Unit tests must pass without FreeCAD installed**; FreeCAD/PySide imports
  must be optional or mocked at the boundary. Qt/GUI tests use
  `QT_QPA_PLATFORM=offscreen` and skip when PySide2/PySide6 is unavailable.
- **Never touch real user data** — rely on `FREECAD_AI_CONFIG_DIR`/fixtures;
  never point tests at the live config, secrets, or wiki.
- **No network in unit tests**; mock HTTP/provider clients at boundaries.
  Integration tests may launch FreeCAD AppImage locally.
- **Write a regression test for every bug fix** (make it fail first where
  practical); test through the user-facing layer (real widgets/pages/registry)
  where meaningful, not only helpers.
- **Do not weaken assertions to pass**; no masking fallback branches in test
  helpers; assert which branch ran. Treat console errors/unhandled Qt
  exceptions as failures.
- **Pre-existing failures** are separated from regressions: verify on base
  branch before attributing.

## Input/Output Expectations

Standard pytest: exit code 0 on pass, markers `integration` deselected by
default (`pyproject.toml` `addopts = "-m 'not integration'"`). Test files
under `tests/unit/` are named `test_*.py`; integration tests carry
`@pytest.mark.integration` / module `pytestmark`.

## Documentation Reference

`CONTRIBUTING.md` §Testing, root `AGENTS.md` §Testing Requirements,
module `AGENTS.md` files for domain invariants.

## Domain-Specific Rules for Agents

- Run targeted tests while iterating; keep heavy/full suites to CI where
  possible (GitHub mirror workflow `ci.yml`).
- Qt/GUI tests require PySide from FreeCAD's Python (bundled) in an offscreen
  environment; update both unit and integration tests when behaviour spans
  the boundary.
- Keep tests deterministic and independent (no ordering or global state
  leaks; reset singletons like config, hooks, MCP manager, icon caches).
