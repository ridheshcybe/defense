# CHECKPOINT

_Last updated: 2026-12-12 (after T80)_

## Done
- Setup: CLAUDE.md, GOAL.md, CHECKPOINT.md, HANDOFF.md (template).
- T80: `git init -b main`; `.gitignore` (incl. `**/._*`, `data/raw/`, `.env*`); `.gitattributes`
  (LF line endings). Verified `git check-ignore` matches `._foo`. Committed.

## In progress
- Nothing. BLOCKED on missing inputs (stop-and-ask fired).

## Next
- T82 (vitest `._*` exclude): needs the frontend code / vitest config.
- T83 (CI): needs to know the test commands for frontend + backend.
- T79 (`docs/KANBAN.md`): needs `docs/SENTINELFUSION_TASKS.tsv`.
- When inputs arrive: copy them in, commit as "chore: import existing project files", then T82.
- TSV row for T80 must be marked Done (100%) once the TSV exists.

## Gotchas
- Missing from repo: `docs/SENTINELFUSION_TASKS.tsv`, `docs/SENTINELFUSION_SPEC.md`,
  `docs/AI_PIPELINE_ARCH.md`, frontend/backend source, seed papers.
- `data/raw/` and `data/processed/` are git-ignored by design.
- No remote configured yet; CI (T83) only runs once pushed to GitHub (user action).
