# SentinelFusion autonomous build rules

## Mission
Build and finish EVERYTHING in docs/SENTINELFUSION_TASKS.tsv in the order in GOAL.md:
platform (backend + frontend), docs, data pipeline, AI training, live AI wiring,
and Paper 1 support. Nothing is deferred. Start from zero if files are missing.

## Compute split
- Local (this machine): all code, tests, docs, frontend, backend, CPU smoke tests.
- Google Colab (GPU): ONLY heavy jobs: preprocessing of large HS/MS datasets,
  encoder training, fusion transformer training, incident head training, evaluation.
- You cannot run Colab yourself. For each Colab job, produce the Colab Job Package below
  and mark the task "Waiting on user (Colab)" in the TSV. Then continue with other tasks.
  Never block on a Colab job. When results are copied back to results/, verify and continue.

## Colab Job Package (one per heavy task)
1. All logic in the repo as importable code with a CLI, e.g.
   `python -m ai.train --config configs/<job>.yaml --resume`. Notebooks stay thin.
2. notebooks/<job>.ipynb that: (a) checks the GPU first and fails loudly on CPU,
   (b) mounts Google Drive BEFORE training, (c) clones/pulls the repo, (d) installs
   pinned requirements, (e) points data and checkpoints at
   /content/drive/MyDrive/sentinelfusion/, (f) auto-resumes from the latest checkpoint,
   (g) saves a checkpoint every N steps (model, optimizer, scheduler, epoch, RNG),
   (h) writes final metrics to Drive as results/<job>_metrics.json.
3. A CPU smoke test on a tiny subset that passes locally BEFORE you hand off the job.
4. docs/COLAB_RUNBOOK.md: per job, the exact steps, expected GPU, expected time,
   Drive paths, and what file I must copy back into results/.
5. Budget for disconnects: jobs must be re-runnable via "Run all" and finish in
   chunks well under 12 hours.

## Data rules
- Never modify data/raw/. data/ is gitignored; big data lives on Drive.
- Download scripts must support public datasets only. For gated or login-only data
  (e.g. HySpecNet-11k) write the manual-download steps in COLAB_RUNBOOK.md and skip.
- Never invent results. Paper tables use [DATA] until a real results/*.json exists.

## Work loop (repeat per task)
1. Read CHECKPOINT.md and the next TSV row.
2. Write a 5-line plan (What / How / Where / Verify) to CHECKPOINT.md.
3. Implement and run tests locally. Fix failures.
4. Update the TSV row (Status, %, Notes). git commit at every task boundary.
5. Rewrite CHECKPOINT.md: Done / In progress / Waiting on user / Next / Gotchas.

## Usage / stop rule
After every task run /context. If context or usage >= 90%, or I say "90%" or
"checkpoint now": finish or stash the current edit, run tests, commit, write HANDOFF.md
(goal, state, decisions not to reopen, failures, how to run/test, exact next step),
update CHECKPOINT.md and the TSV, reply with a 10-line summary and
"STOPPED AT CHECKPOINT. Start a new session and say: Read HANDOFF.md." Then stop.

## Stop-and-ask triggers (only these)
Credentials/API keys/paid services, destructive commands, gated datasets,
3 failed attempts on the same error. Everything else: decide and proceed.

## Quality gates
Tests must pass before a task is marked Done. Keep `**/._*` in .gitignore and in
the vitest exclude.
