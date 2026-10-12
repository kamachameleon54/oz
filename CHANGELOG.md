# Changelog

## 0.2.0 (2026-10-12)

- `scarecrow` 0.4.0: the rules-file template asks that every settled rule carry its reason and the date it was decided, so a new session reads the line and moves on instead of reopening the question. Longer reference files open with a contents line. The bundled `check_brain.py` matches the current canonical script, which adds check M20 (a source in `raw/` that no wiki page compiles).
- `handoff` 1.8.0: connector-aware handoffs. A handoff can carry an optional CONNECTORS section naming the connectors the next session needs, when the brain's rules keep some off by default. The purposes-and-templates reference opens with a contents line.
- `capsule` 4.0.0: unchanged.

## 0.1.0 (2026-10-08)

First release, with three skills:

- `scarecrow` 0.3.0: builds or adopts a second brain for Claude Code and Codex.
- `handoff` 1.7.0: carries unfinished work into a new session; points at a brain's `status.md` and `open-questions.md` when one is present.
- `capsule` 4.0.0: preserves the reasoning behind finished work inside the brain.
