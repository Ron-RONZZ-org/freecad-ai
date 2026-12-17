# AGENTS.md — docs Agent Instructions

## Summary

Historical design/plan documents, hook examples, and superpowers specs/plans
kept in the repository for developer context.

## Purpose and Expected Behavior

- `docs/specs/*.md` — feature design + implementation plan records
  (image support, user tools, hooks, skill optimizer, vision routing,
  geometry validation, …).
- `docs/hooks/file-attach-example/` — example `file_attach` hook for
  converting non-text attachments.
- `docs/superpowers/specs/` and `docs/superpowers/plans/` — detailed
  design/implementation plan records for larger features (MCP dual-era
  server, external agent companion, per-profile thinking, settings frame,
  fallback models, headless executor, …).

## Constraints and Invariants

- **These are context, not live contracts.** When code and docs disagree,
  the code and module `AGENTS.md` are authoritative; do not implement a
  spec's obsolete decision without checking current behaviour/tests.
- Do not edit historical records to rewrite history; add a new spec/plan or
  update README/module docs for current behaviour.
- No secrets, real credentials, user-specific paths, or private wiki
  content in docs; docs in this repo must be safe to publish.
- Keep examples runnable/minimal (`docs/hooks/file-attach-example`).

## Input/Output Expectations

Markdown files; no generated build steps. Existing plans may reference old
file paths (e.g. `provider_section.py`) that have since been refactored —
note supersession in new documents rather than rewriting history.

## Documentation Reference

Root `AGENTS.md` §Documentation Standards, `README.md`, `CHANGELOG.md`,
per-module `AGENTS.md` files.

## Domain-Specific Rules for Agents

- When a feature's design changes, update the relevant module `AGENTS.md` and
  `README.md`/`CHANGELOG.md`; historical `docs/` files remain as written.
- Keep hook examples working with the current hook event/context contract
  (`freecad_ai/hooks/AGENTS.md`).
