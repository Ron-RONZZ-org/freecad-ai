# AGENTS.md — Resources Agent Instructions

## Summary

FreeCAD workbench documents bundled with the addon (uppercase `Resources/`,
distinct from lowercase `resources/` icons/assets).

## Purpose and Expected Behavior

- `Resources/Documents/Overview.md` — short user-facing overview shown by
  FreeCAD (linked from `package.xml` `readme` URL) describing features,
  requirements and getting started.
- Keep it aligned with the high-level feature list and requirements in
  `README.md` (no contradicting version numbers/feature claims).

## Constraints and Invariants

- Markdown only; no code dependencies. Do not place icons/assets here.
- Do not claim features that do not exist or requirements that differ from
  `README.md`/`package.xml` (e.g. FreeCAD 1.0+, LLM provider needed).
- Credential pointers only — never secrets or user-specific paths.

## Input/Output Expectations

Plain Markdown consumed by FreeCAD's addon metadata and readers.

## Documentation Reference

`README.md`, `package.xml`, root `AGENTS.md`.

## Domain-Specific Rules for Agents

- When user-facing features/requirements change, update both this overview
  and `README.md` in the same commit.
- Keep the file concise (it is a quick overview, not the full manual).
