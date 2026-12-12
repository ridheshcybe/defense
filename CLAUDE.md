# SentinelFusion autonomous build rules

## Mission
Complete tasks from docs/SENTINELFUSION_TASKS.tsv in the order in GOAL.md.
Spec source of truth: docs/SENTINELFUSION_SPEC.md and docs/AI_PIPELINE_ARCH.md.

## Scope
- IN SCOPE: Freebuff work (process, spec/docs, frontend, data collectors) and Year-1 paper writing support.
- OUT OF SCOPE until I say "/resume-ai": all model training (T37-T40, T58-T64) and live AI wiring (T41, T65-T67).
- Never modify raw data in data/raw/. Never invent experimental results; leave [DATA] placeholders.

## Work loop (repeat per task)
1. Read CHECKPOINT.md and the next task row in the TSV.
2. Write a 5-line plan (What / How / Where / Verify) to CHECKPOINT.md before coding.
3. Implement. Run tests (frontend + backend) and fix failures.
4. Update the TSV row (Status, % Complete, Notes).
5. git commit (small, clear message) at every task boundary.
6. Rewrite CHECKPOINT.md: Done / In progress / Next / Gotchas, with a timestamp.
Update after EVERY task, never in batches.

## Usage / stop rule
- After every task, run /context (or read the statusline) and check Settings > Usage if I have reported it.
- If context or usage is >= 90%, or I say "90%" or "checkpoint now":
  1. Finish or safely stash the current edit. Do not start a new task.
  2. Run tests and commit working state.
  3. Write HANDOFF.md: goal, current state, decisions (do not reopen), what failed, how to run/test, exact next step.
  4. Update CHECKPOINT.md and the TSV.
  5. Reply with a 10-line summary and the line: "STOPPED AT CHECKPOINT. Start a new session and say: Read HANDOFF.md."
  6. Do nothing further.

## Stop-and-ask triggers
Ambiguous requirement, destructive command, anything needing credentials, API keys or paid services, or 3 failed attempts on the same error.

## Quality gates
Tests must pass before marking Done. Add `**/._*` to .gitignore and the vitest exclude.
