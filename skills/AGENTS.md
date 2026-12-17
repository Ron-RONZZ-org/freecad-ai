# AGENTS.md — skills Agent Instructions

## Summary

Built-in **skills** shipped with the workbench (Agent Skills format). Each
directory under `skills/` is one reusable `/command`/instruction set the
chat model can follow, optionally with deterministic scripts and geometry
validation.

## Purpose and Expected Behavior

Each skill is a directory:

```
skills/<name>/
├── SKILL.md          # required: YAML frontmatter + instructions
├── VALIDATION.md     # optional: parameter/check declarations for auto-validation
├── handler.py        # optional: deterministic Python `execute(...)` handler
└── resources...      # optional allowlisted reference files
```

- **`SKILL.md`** frontmatter `name` (matches directory, lowercase/hyphen) and
  `description` (short, ≤1024 chars; prompt list shows ~300). The body tells
  the LLM exact tool names, parameter defaults and construction steps.
- **`VALIDATION.md`** declares expected parameters and checks evaluated by
  `freecad_ai/extensions/skill_validator.py` (safe arithmetic, no `eval`).
- **`handler.py`** optional deterministic execution path invoked by the skill
  system.
- Skills are invoked as `/name` in the chat input (or selected via the
  skills registry/commands); loaded from built-in `skills/`, configured extra
  dirs, then the user skills dir (later wins on name clash).

Currently shipped: `enclosure`, `gear`, `fastener-hole`, `thread-insert`,
`lattice`, `sketch-from-image`, `technical-drawing`, `create-validation`,
`optimize-skill`, `skill-creator`.

## Constraints and Invariants

- **Directory name == frontmatter `name`**; keep descriptions within limits
  and concrete (skill list uses the description).
- **Use exact structured tool names** (`create_body`, `create_sketch`,
  `pad_sketch`, `pocket_sketch`, `fillet_edges`, …) — not raw Python code
  unless the skill is explicitly about code; follow the existing skills'
  style with a "Critical rules" section and default values for every
  parameter.
- **Validation scripts run inside the FreeCAD executor safety model**; never
  add network calls, shell commands, or side effects outside the active
  document.
- **Built-in skills are read-only at runtime**; users can override by
  creating a same-named skill in their config skills directory. Do not add
  per-user state under `skills/`.
- `technical-drawing` requires `export_drawing` (refuses console mode);
  `sketch-from-image` expects a vision-capable profile or `describe_image`
  fallback. Keep such requirements documented in `SKILL.md`.
- Keep line lengths reasonable and existing skills' convention (frontmatter,
  headings, dimensions in mm).

## Input/Output Expectations

A skill's `SKILL.md` body is injected into the system/user prompt when
invoked; `VALIDATION.md` is parsed into checks; `handler.py` returns results
via the skill execution contract. File/reference access is confined to the
skill directory allowlist.

## Documentation Reference

`CONTRIBUTING.md` §New Skills, `README.md` §Skills,
`freecad_ai/extensions/AGENTS.md` (registry/limits/validation),
`skills/skill-creator/SKILL.md`.

## Domain-Specific Rules for Agents

- Add a new skill as a new directory with `SKILL.md` (+ optional
  `VALIDATION.md`/`handler.py`), and list it in README/CHANGELOG if
  user-facing. Test SKILL.md frontmatter parses and validation checks run
  (`tests/unit/` skill tests).
- Do not change the Agent Skills frontmatter subset without updating
  `extensions/skill_frontmatter.py` and tests.
- Prefer updating an existing skill over adding near-duplicates.
