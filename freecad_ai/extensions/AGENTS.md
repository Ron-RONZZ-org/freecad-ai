# AGENTS.md — extensions Agent Instructions

## Summary

User/skill extension system: skills registry and skill frontmatter,
validation/evaluation helpers, user-authored tool discovery, the project
`AGENTS.md` loader, and starter templates.

## Purpose and Expected Behavior

- **`skills.py`** — `SkillsRegistry` scans built-in `skills/` → extra skill
  dirs (`extra_skill_dirs`) → user `SKILLS_DIR`; later folders win name
  clashes. Each skill is a directory with `SKILL.md` (required; YAML
  frontmatter `name`, `description`), optional `handler.py` (`execute`),
  `VALIDATION.md`, and allowlisted reference/resource files. Slash-command
  trigger comes from frontmatter/name; description limits (`DESCRIPTION_MAX`
  1024, prompt list 300), file/byte allowlist limits.
- **`skill_frontmatter.py`** — minimal YAML frontmatter parser for the Agent
  Skills subset (no external YAML dependency).
- **`skill_validator.py`** — parses `VALIDATION.md` parameter definitions and
  rules; evaluates safe arithmetic (no `eval`), runs geometry checks and
  computes pass rate.
- **`skill_evaluator.py` / `skill_scripts.py`** — evaluation framework for
  the skill optimizer and wrapper for running a skill's Python script inside
  FreeCAD.
- **`user_tools.py`** — scans `.py` / `.FCMacro` files in `USER_TOOLS_DIR`,
  validates by **AST only** (no execution) — supported type hints
  `float/int/str/bool`, public functions, docstring warnings — then imports
  and wraps functions as `ToolDefinition`s (names prefixed `user_`).
- **`agents_md.py`** — loads the user-project instruction file
  (`AGENTS.md`/`FREECAD_AI.md`) from active document dir → up to 3 parents →
  `CONFIG_DIR`; first found wins unless `merge_agents_md` concatenates
  least-specific-first; supports `<!-- include: file.md -->` (max depth 5)
  and `{{variable}}` substitution.
- **`file_templates.py`** — starter templates for new hooks and user tools.

## Constraints and Invariants

- **Never execute untrusted skill/user-tool code during validation**; AST
  validation only. Importing/executing happens only after validation and
  only from the configured directories.
- **No external dependencies** (including PyYAML — frontmatter parser is
  minimal and tested); keep validation errors explicit and user-readable.
- **Skill name/path safety:** reject path traversal/unsafe names; resolve
  reference files inside the skill directory allowlist; enforce file-count and
  byte caps.
- **Skill precedence is built-in → extra dirs (list order) → user dir; a
  later folder's skill wins.** Do not change this order without updating
  docs/tests.
- **`VALIDATION.md` arithmetic is parsed safely** (no Python `eval`);
  unsupported expressions must fail validation clearly.
- **`load_agents_md` merge order:** least specific first so the project file
  is sent last and overrides global defaults; includes resolve relative to
  each file's own directory. Never allow include recursion past depth limit.
- **User tools naming:** generated tool names must be unique and prefixed
  `user_`; disabled names from `user_tools_disabled` are skipped; macro-dir
  scanning only when `scan_freecad_macros` is enabled.

## Input/Output Expectations

`SkillsRegistry` returns `Skill` objects (name, description, body,
frontmatter, handler/validation paths, references/files allowlists);
`validate_file` returns `ValidationResult`; `load_user_tools` returns
`ToolDefinition` list; `load_agents_md()` returns processed text or `""`.

## Documentation Reference

`README.md` §Skills / §User Extension Tools / §AGENTS.md,
`CONTRIBUTING.md` §New Skills, `docs/specs/` (skills/user-tools designs),
`docs/hooks/file-attach-example`.

## Domain-Specific Rules for Agents

- Skill format changes must update `skills/AGENTS.md`, README, the skills
  tests and (if user-visible) CHANGELOG.
- Keep validators pure and deterministic; add unit tests for malformed
  frontmatter/validation files and traversal attempts.
- Do not add network access to extension loading; keep it local and lazy.
