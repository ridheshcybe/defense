# HANDOFF

_Written 2026-12-12 ~14:20 at a precautionary checkpoint (context meter not readable by the
agent; session was long and the next phase is large)._

## Goal
Build all of SentinelFusion from scratch per CLAUDE.md / GOAL.md: platform (FastAPI + React),
docs, data pipeline, AI pipeline (GPU jobs as Colab Job Packages), live wiring, Paper 1.
Task source of truth: `docs/SENTINELFUSION_TASKS.tsv` (view: `docs/KANBAN.md`).

## Current state (last commit: see `git log -1`)
- Phase 1 Foundation: DONE (git, `._*` excludes, CI workflow, docs skeleton, Kanban export).
- Phase 2 Bootstrap docs: spec v0.1, API contract v0.1, TSV DONE. Leftovers TODO: T75 overview,
  T77 query->SQL, T78 ontology->warehouse, T76 experiments table, T71 DATASETS.md.
- Phase 3 Backend: DONE (T01-T06). Frontend: DONE (T10-T15, T68, T70). Verified in browser.
- Phase 4 Data: collectors + quality + manifest DONE (T53-T57). TODO: T71, T50 downloads,
  T51 preprocessing + CPU smoke test, T52 Colab preprocessing package.
- Phase 5-7: not started.
- Tests: backend 41 passed, frontend 18 passed, typecheck + lint clean, build OK.

## Decisions (do not reopen)
1. Layout: one root `pyproject.toml`; Python packages `api/`, `pipeline/`, `ai/`; tests in
   `tests/`; frontend in `frontend/` (Vite 8, React 19, TS 7, vitest 5, react-leaflet, jsPDF).
2. Python venv `.venv` on Python 3.12 (not 3.14: torch wheels).
3. Spec v0.1 written from scratch: 5 modalities (HS, MS, RGB, VID, TXT); incident types
   none/wildfire/flood/oil_spill/algal_bloom/industrial_plume/landslide; severity 0-4;
   roles analyst/responder/decision_maker/admin.
4. Auth = HMAC-signed bearer tokens (`SENTINEL_SECRET` env, random per process if unset);
   demo users seeded in `api/store.py` (password constant `DEMO_PASSWORD`, demo only).
5. In-memory store behind `Store` class (swap for Postgres later, same interface).
6. Inference behind `Predictor` protocol; `MockPredictor` is deterministic; `FallbackPredictor`
   wraps the real model (T65) and falls back to mock with `fallback: true`.
7. Predictions with type != none and confidence >= 0.5 record an incident and broadcast
   `incident.created` (in API_CONTRACT.md). Identical predict requests hit a 5-min cache.
8. Fusion design: temporal-decay attention bias `-lambda_m * |t_i - t_j|`; epistemic = MC dropout,
   aleatoric = predicted variance; temperature scaling for calibration (spec section 5).
9. Public HS/MS datasets are land-cover, not incidents: encoders pre-train on them; incident
   heads need incident-labelled public data (Sen1Floods11, CaBuAr/Sen2Fire, MARIDA candidates).
   Synthetic-label runs are pipeline checks only and must be labelled `synthetic`.
10. `data/raw/` is write-once (`RawStore` refuses overwrite). Whole `data/` is git-ignored.
11. Old task IDs kept where meaning was known; new ones added (see TSV).
12. Commits batched per coherent group for the frontend (T11-T15, T68, T70 in one commit).

## What failed / gotchas
- Python `Path.read_text()` defaults to cp1252 here and corrupted CHECKPOINT.md once.
  ALWAYS pass `encoding="utf-8"`.
- `git commit` warns about CRLF->LF: harmless (`.gitattributes` enforces LF).
- starlette TestClient emits an anyio DeprecationWarning: third-party, ignore.

## How to run / test
```
.venv\Scripts\python -m pytest -q                       # backend + pipeline (41)
cd frontend; npm test; npm run typecheck; npm run lint; npm run build
.venv\Scripts\python -m uvicorn api.main:app --port 8000   # API
npm --prefix frontend run dev                               # web on :5173 (proxies /api, /ws)
.venv\Scripts\python -m pipeline.collect --source satellite --aoi-id aoi_0001 --bbox 8.45 45.80 8.75 46.10 --dry-run
.venv\Scripts\python scripts/task.py set <ID> <Status> <pct> "<notes>"   # also rebuilds KANBAN.md
```
Browser preview configs: `.claude/launch.json` (`api`, `web`).

## Exact next step
T71: write `docs/DATASETS.md` (MDAS, Ticino, HYPSO-1, Wyvern open data, Indian Pines, Salinas,
Sentinel-2, plus incident-label candidates; licence, access URL, size, gated?). Then T50
`pipeline/datasets.py` download scripts (public only; HySpecNet-11k = manual steps in
`docs/COLAB_RUNBOOK.md`), then T51 preprocessing with a CPU smoke test on a synthetic cube.
Install CPU torch into .venv before Phase 5: `pip install torch --index-url https://download.pytorch.org/whl/cpu`.
