# HANDOFF

_Rewritten 2026-12-13 during Phase 7 (Paper 1 support)._

## Goal
Build all of SentinelFusion from scratch per CLAUDE.md / GOAL.md: platform (FastAPI + React),
docs, data pipeline, AI pipeline (GPU jobs as Colab Job Packages), live wiring, Paper 1.
Task source of truth: `docs/SENTINELFUSION_TASKS.tsv` (view: `docs/KANBAN.md`).

## Current state (last commit: see `git log -1`)
- Phase 1 Foundation: DONE (git, `._*` excludes, CI workflow, docs skeleton, Kanban export).
- Phase 2 Bootstrap docs: spec v0.1, API contract v0.1, TSV, T71 DATASETS.md DONE. Leftovers
  T75, T76, T77, T78 DONE (2026-12-13).
- Phase 3 Backend: DONE (T01-T06). Frontend: DONE (T10-T15, T68, T70). Verified in browser.
- Phase 4 Data: DONE in code (T53-T57, T50, T51). T52 Colab run DONE 2026-12-13
  (results/preprocess_metrics.json; Indian Pines/Salinas missing_manual, optional).
- Phase 5: code DONE (T58-T63). Colab packages T37, T38, T39 ready; user runs the chain
  T37 -> T38 -> T39 (all "Waiting on user (Colab)").
- Phase 6: T65, T66, T67 DONE.
- Phase 7: T85, T86 DONE; T84 waiting on user (confirm seeds); T88 draft 80%; T89 waiting on Colab.
- Remote: origin = github.com/ridheshcybe/defense, main force-pushed at user's request;
  old main preserved as `legacy-main`.
- T90 prototype DONE: scripts\demo.ps1, docs/DEMO.md, in-app tour, shareable page docs/showcase/.
  Paper 1 Figure 1 (methodology) DONE.
- T88 90%: Related Work TODOs resolved; only a systematic database search remains.
- Tests: backend+pipeline+ai 175 passed, frontend 33 passed, typecheck + lint clean, build OK.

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
13. Downloader uses stdlib urllib (no new deps); readers need `tifffile` + `scipy` (extras
    `data` and `dev`). Raw zips (Sen2Fire, MARIDA) are read in place, never extracted.
14. Splits: official splits where a dataset has them (Sen1Floods11 CSVs, MARIDA txt, Sen2Fire
    paper scenes 1-2/3/4); otherwise spatial blocks of `block` x `block` tiles, hashed.
15. Tiles are stored normalised (float16) with train-only stats; labels -1 = ignore.
16. MARIDA has no oil-spill class: used as algal_bloom proxy (sargassum) only.
17. EHU (Indian Pines/Salinas) returns 403 to scripts: manual download, not automated.
18. HS/MS encoder is band-count agnostic (spectral Conv3d + adaptive pool over bands), so one
    set of weights covers 11/13-band S2 and 200-band AVIRIS. Patch 8, d=256.
19. Fusion decay bias uses the KEY's modality lambda; CLS as key is never decayed; lambda =
    softplus(raw) per modality. Time = age in days, CLS t=0.
20. Uncertainty: total = predictive entropy, aleatoric = expected entropy, epistemic = MI,
    all / log(C) -> [0,1]. Severity = CORAL ordinal. Text default = offline hashing embedder.
21. Training split: encoders produce per-observation embeddings once (T37), cached; fusion +
    heads (ai.model.FusionClassifier) train/evaluate on those batches (T38/T39).
22. Metrics JSON always carries `synthetic`, `data`, `git_commit`, `model_config`; macro-F1
    and AUC skip classes absent from the test set (reported as null, not 0).
23. Registry: versions are per-name integers; one production per name; synthetic entries
    need allow_synthetic and can never be promoted; resolve() re-hashes the checkpoint.
    T39 must put `manifest_sha256` and `datasets` into the checkpoint's `data` dict so they
    flow into the metrics JSON and the registry.
24. Training jobs: batch for step s = f(seed, s) (StepBatchSampler); checkpoints hold
    model/opt/sched/scaler/step/RNG; atomic writes; latest.pt + last `keep` step files;
    `max_hours` session cap < 12 h. Augmentation happens in the loop with a per-step
    generator (TileDataset augment=False) so resume stays exact.
25. Pre-training = one shared encoder, per-dataset seg heads (label spaces differ), shared
    masked-band recon head; one dataset per batch, sampled by train size.
26. Events (T38): tile positive if mapped classes cover >= min_frac of labelled pixels
    (class_hist from T37 export); event = up to max_obs tiles of one scene; first rule in
    label_map wins; severity -1 (unknown) for incidents, 0 for none; ages 0 (no invented
    timestamps). MARIDA sargassum (ids 1,2 after -1 shift; checked vs Zenodo) = algal_bloom proxy.
27. Resume guard: checkpoints store a config fingerprint; mismatch -> RuntimeError (new
    checkpoint_dir needed). Events cache rebuilds automatically when its config changes.
28. T39 registers `fusion` with companion `encoder` (paths relative to results/, so the repo
    layout results/ + checkpoints/ mirrors Drive). Only real runs are promoted; checkpoints
    stay git-ignored, metrics + registry.json are committed.
29. Serving: only `api.main:app` loads the registry model (default_predictor); create_app()
    defaults to the mock. Real predictor uses `features` (dim 256) or HS/MS tile uris under
    SENTINEL_DATA_ROOT (traversal refused); TXT/RGB/VID ignored until trained; no usable
    observation -> mock with fallback=true. Severity = documented rule (no labels exist).
    A lock serialises inference (MC dropout toggles module state).
30. UI model status (T66) comes only from /api/models + each Prediction.model/fallback.
    Browser check of the real path: build a small promoted registry + one .npz tile in the
    scratchpad, run uvicorn with SENTINEL_REGISTRY / SENTINEL_DATA_ROOT set (temporary
    launch config, removed afterwards). Root .gitignore must keep `/data/` anchored.
31. Latency (T67): `python -m api.bench` = production architecture, random weights, so the
    output says weights "untrained" and is latency only. After training re-run with
    `--registry results/registry.json --data-root data/processed`. Exceptions with
    `expected = True` (UnsupportedInput) fall back with an INFO line, no traceback.
32. Warehouse: api/warehouse_schema.sql is the source; docs/ONTOLOGY_WAREHOUSE.md embeds it
    verbatim (test). Portable SQL only (no date functions; :since params). Seeded incident
    ids are inc_0004.. (counter shared with AOIs).
33. EXPERIMENTS.md is pre-registered: do not change criteria after results arrive. Real
    events are single-modality with age 0: never report without_X ablations as fusion
    gain, never claim temporal-decay benefits from real data.
34. Paper: cite only keys in docs/research/seeds.yaml (test enforces); references.bib is
    generated (never hand-edit); numbers only via paper_tables.py macros/tables. Build with
    pdflatex+bibtex (see docs/research/README.md for the MiKTeX PATH quirk).

## What failed / gotchas
- Python `Path.read_text()` defaults to cp1252 here and corrupted CHECKPOINT.md once.
  ALWAYS pass `encoding="utf-8"`.
- `git commit` warns about CRLF->LF: harmless (`.gitattributes` enforces LF).
- starlette TestClient emits an anyio DeprecationWarning: third-party, ignore. tifffile emits
  a NumPy 2.5 DeprecationWarning: third-party, ignore.
- Listing the whole sen1floods11 GCS bucket takes ~1-3 min (pagination); be patient.

## How to run / test
```
.venv\Scripts\python -m pytest -q                       # backend + pipeline (41)
cd frontend; npm test; npm run typecheck; npm run lint; npm run build
.venv\Scripts\python -m uvicorn api.main:app --port 8000   # API
npm --prefix frontend run dev                               # web on :5173 (proxies /api, /ws)
.venv\Scripts\python -m pipeline.collect --source satellite --aoi-id aoi_0001 --bbox 8.45 45.80 8.75 46.10 --dry-run
.venv\Scripts\python scripts/task.py set <ID> <Status> <pct> "<notes>"   # also rebuilds KANBAN.md
.venv\Scripts\python -m pipeline.datasets list                       # dataset registry
.venv\Scripts\python -m pipeline.prepare --config configs/colab/preprocess_smoke.yaml   # T52 smoke
```
Browser preview configs: `.claude/launch.json` (`api`, `web`).

## Exact next step
User: confirm seeds (T84); run the Colab chain T37 -> T38 -> T39 and copy results back;
then `python scripts/paper_tables.py` and `python -m api.bench --registry results/registry.json`,
and update the numbers in docs/showcase/index.html (republish the artifact).
