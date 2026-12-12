# SentinelFusion — Goal and build order

## End goal
Finish all in-scope SentinelFusion tasks (process, spec/docs, frontend, data collectors)
and Year-1 paper writing support, as tracked in `docs/SENTINELFUSION_TASKS.tsv`.
Model training (T37-T40, T58-T64) and live AI wiring (T41, T65-T67) stay out of scope
until the user says "/resume-ai". See CLAUDE.md for rules.

Work the phases in order. Within a phase, work the tasks in the order listed.
Keep each task small (roughly 10–15 minutes) so context does not fill mid-task.

## Phase 1 — Foundation
- [x] T80 — git init (+ `.gitignore` with `**/._*`)
- [ ] T82 — vitest exclude for `**/._*`
- [ ] T83 — CI (GitHub Actions workflow running frontend + backend tests)
- [ ] T79 — Kanban export file `docs/KANBAN.md` (the agent cannot create the GitHub Projects board)

## Phase 2 — Spec and docs
- [ ] T77 — query → SQL mappings
- [ ] T78 — ontology → warehouse mapping
- [ ] T75 — plain-language overview
- [ ] T47 / T76 — experiment table

## Phase 3 — Frontend
- [ ] T68 — full uncertainty UI
- [ ] T70 — WebSocket updates (mock-backed for now)

## Phase 4 — Data collectors (dry-run mode; the agent has no keys)
- [ ] T53 — satellite collector
- [ ] T54 — webcam collector
- [ ] T55 — news collector
- [ ] T56 — data-quality rules
- [ ] T57 — manifest

## Phase 5 — Paper support
- [ ] T84–T85 — literature matrix scaffold
- [ ] T88 — Related Work draft from the saved seed papers
- [ ] `.tex` skeleton with `[DATA]` placeholders

## Manual tasks (user / T, not the agent)
- Create the GitHub Projects board (import from `docs/KANBAN.md`).
- Download gated datasets (e.g. HySpecNet-11k).
- Provide any API keys for live collector runs.
