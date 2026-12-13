# CHECKPOINT

_Last updated: 2026-12-13 (methodology figure + T90 prototype)_

## How to test
- Dev servers: `.venv\Scripts\python -m uvicorn api.main:app --port 8000` and
  `npm --prefix frontend run dev` (Vite proxies /api and /ws to :8000).
- Backend + pipeline: `.venv\Scripts\python -m pytest -q` (repo root, 175 tests; torch tests need CPU torch in .venv)
- Preprocessing smoke: `.venv\Scripts\python -m pipeline.prepare --config configs/colab/preprocess_smoke.yaml`
- Datasets: `.venv\Scripts\python -m pipeline.datasets list | plan <id> | download <id>`
- Frontend: `cd frontend; npm test; npm run typecheck; npm run build`
- Update a task: `.venv\Scripts\python scripts/task.py set <ID> <Status> <pct> "<notes>"`
  (also regenerates docs/KANBAN.md)
- Run API: `.venv\Scripts\python -m uvicorn api.main:app --reload` (demo users: analyst,
  responder, manager, admin; password = `DEMO_PASSWORD` in api/store.py)

## Done
- T80 git init; T82 vitest `**/._*` exclude (verified with decoy); T83 CI workflow;
  T81 docs skeleton; T72 spec v0.1; T73 API contract v0.1; T74 regenerated TSV; T79 KANBAN.md.
- Backend v0.1 (27 tests): T01 schemas/store/demo seed, T02 HMAC auth + RBAC,
  T03 AOI/incident routes, T04 mock predict + FallbackPredictor, T05 logging/rate-limit/cache,
  T06 WebSocket /ws/incidents.
- Frontend v0.1 (18 tests, lint clean): T10 API client, T11 login/RBAC shell, T12 Leaflet map,
  T13 four role views, T68 uncertainty UI, T14 onboarding, T15 PDF brief, T70 WS live updates.
- Verified end to end in browser (api + web via .claude/launch.json): login -> onboarding ->
  predict -> incident appears live over WebSocket; no console errors.
- Data (41 backend tests total): T53 Sentinel-2 STAC collector (live search verified), T54 webcam,
  T55 RSS news, T56 quality rules, T57 append-only manifest + `python -m pipeline.collect`.
- T71 docs/DATASETS.md: 14 datasets; licences checked via host APIs where possible
  (Sen2Fire, MARIDA, Wyvern = CC-BY-4.0; CaBuAr = CDLA-Permissive-2.0; others flagged Unconfirmed).
- T50 pipeline/datasets.py: Zenodo/HF/GCS/STAC resolvers, resume, checksums, write-once,
  SOURCE.jsonl provenance. Auto: sen1floods11, sen2fire, cabuar, marida, wyvern_open. Live
  download verified (sen1floods11 subset).
- T51 pipeline/preprocess.py: readers synthetic/npy/mat/sen1floods11/sen2fire/marida; tiling,
  spatial block splits + overlap leakage guard, train-only normalisation, manifest.csv,
  stats.json. Verified on real Sen1Floods11 chips. configs/preprocess/*.yaml.
- T52 package: pipeline/prepare.py (resumable, atomic per dataset), notebooks/preprocess.ipynb,
  configs/colab/preprocess*.yaml, runbook section. CPU smoke passes.
- Remote: origin = https://github.com/ridheshcybe/defense. User chose to overwrite main; old
  main (incl. a collaborator's commits) preserved as branch `legacy-main`.
- T58 ai/encoders.py SpectralSpatialEncoder (band-agnostic) + EncoderPretrainModel (seg +
  masked-band recon) + ai/data.py TileDataset; T59 RGB/VID/TXT encoders; T60 ai/fusion.py
  temporal-decay fusion; T61 ai/heads.py heads, MC dropout, temperature scaling, ECE.
- T62 ai/evaluate.py (+ ai/model.py FusionClassifier on cached embeddings, ai/synthetic.py):
  metrics, latency, ablations, CLI. Smoke: `python -m ai.evaluate --smoke --out results/evaluate_smoke_metrics.json`.
- T63 ai/registry.py: results/registry.json, `python -m ai.registry list|register|promote|show|verify`;
  `Registry().resolve(name)` gives the hash-verified production checkpoint (for T65).
- T37 package: ai/train.py, configs/train_encoder{,_smoke}.yaml, notebooks/train_encoder.ipynb,
  runbook section. Smoke: `python -m ai.train --config configs/train_encoder_smoke.yaml --resume`.
- T38 package: ai/events.py, ai/train_fusion.py, configs/train_fusion{,_smoke}.yaml,
  notebooks/train_fusion.ipynb, runbook. Smoke: `python -m ai.train_fusion --config configs/train_fusion_smoke.yaml --resume`.
  Both training jobs refuse to resume a checkpoint made with a different config.
- T39 package: ai/eval_job.py, configs/eval_fusion{,_smoke}.yaml, notebooks/eval_fusion.ipynb,
  runbook. Smoke: `python -m ai.eval_job --config configs/eval_fusion_smoke.yaml` (chains
  T38 + T37 smokes). Registry entries carry companion files (encoder) with hashes.
- T65 api/real_predictor.py: served app (`api.main:app`) uses the registry's production
  `fusion` model via FallbackPredictor, else the mock; `create_app()` still defaults to the
  mock (tests). Env: SENTINEL_MODEL=mock, SENTINEL_REGISTRY, SENTINEL_MODEL_NAME,
  SENTINEL_DATA_ROOT. Rules in API_CONTRACT.md "Real model rules".
- T66 frontend: ModelStatusBadge in the top bar (all roles), PredictionModelNote under
  predictions, tile-path field (HS/MS uri). lib/model.ts holds the wording rules.
  .gitignore `data/` was hiding frontend/src/data: now `/data/`.
- T67 api/bench.py + docs/LATENCY.md: all latency targets met (worst real p95 307 ms at
  16 threads, 802 ms at 1 thread). Re-run with --registry after the Colab chain.
- Phase 2 docs done: OVERVIEW (T75), EXPERIMENTS (T76, 9 hypotheses, H6/H7 not testable
  on public data), QUERY_SQL_MAPPINGS (T77, 12 queries) and ONTOLOGY_WAREHOUSE (T78) with
  api/warehouse_schema.sql + api/warehouse.py; queries are run in tests/test_warehouse.py.
  ai/evaluate.py also writes metrics.uncalibrated (for H3).
- Phase 7: docs/research/ seeds (28 verified candidates), literature matrix, paper1/main.tex
  (builds, 7 pages), scripts/paper_tables.py (results-only tables), fetch_refs.py.
  Baselines added: metrics.baselines (val prior) and encoder majority_miou.

- Paper 1 Figure 1 (docs/research/paper1/fig_method.tex): TikZ methodology diagram, 8 numbered
  stages in two rows, dashed = implemented but untrained. Built PDF committed (paper1/main.pdf).
- T90 prototype: `scripts\demo.ps1` (one command), api/demo.py (synthetic demo model +
  5 scenarios, /api/demo/* only with SENTINEL_DEMO_SCENARIOS), in-app "How it works" tour with
  live demo player (frontend/src/views/TourView.tsx), docs/DEMO.md, shareable page
  docs/showcase/ published as private artifact "SentinelFusion system tour".
  Fixed: tour flag and admin "View as" survived sign-out (Shell now keys SignedIn by user).
  Tests: backend 174, frontend 33.

- T88 Related Work TODOs resolved (ECE source checked in full text, Salinas reference,
  novelty claim scoped). fetch_refs.py supports `manual:` seeds (no DOI: metadata + url).
  Seeds now 30 (naeini2014binary, grana_salinas added, both confirmed: false).

## In progress
- T88 at 90%: systematic database search (IEEE Xplore / Scopus) before submission; full-text
  checks of the remaining seeds.

## Waiting on user
- Fill configs/collectors.yaml with licensed webcams + RSS feeds (copy the .example).
- T52 DONE 2026-12-13: results/preprocess_metrics.json (3 MS datasets done; indian_pines and
  salinas missing_manual, optional: download the 4 .mat files in a browser, put them on Drive,
  Run all notebook 1 again, it skips finished datasets).
- T37 Colab run (next): notebooks/train_encoder.ipynb, Run all until `finished: True`;
  copy `results/train_encoder_metrics.json` back.
- T38 Colab run (after T37): notebooks/train_fusion.ipynb until `finished: True`; copy
  `results/train_fusion_metrics.json` back.
- T39 Colab run (after T38): notebooks/eval_fusion.ipynb; copy back fusion_eval_metrics.json,
  registry.json and the two checkpoints (table in COLAB_RUNBOOK.md), then
  `python -m ai.registry verify` must print `registry OK`.
- Optional manual downloads: Indian Pines + Salinas (EHU blocks scripts, 403).
- HySpecNet-11k: a Dryad record says retracted for licensing; do not use until clarified.

## Next
- User: confirm seeds (T84); Colab chain T37 -> T38 -> T39 (T52 done); then paper_tables.py.

## Gotchas
- Demo scenario stories must only claim behaviour tests/test_demo.py checks; the wildfire
  scenario sits near the 0.5 "Highly uncertain" cut-off, so its story says only "warning".
- TikZ style names `out` and `step` clash with built-in keys (use `result`, `stepno`).
- PMC and ojs.aaai.org answer automated fetches with bot checks: do not bypass; use arXiv/ar5iv.
- Toy embeddings for tests must not put the signal along the all-ones direction: LayerNorm
  removes the per-token mean and the model cannot see it (cost an hour of debugging).
- Real-data limits (reported in metrics, keep them in the paper): no severity labels, no
  multi-date sequences (temporal_signal false), algal_bloom = MARIDA sargassum proxy, no
  oil_spill / industrial_plume / landslide training labels.
- DataLoaders in resumable jobs need their own `generator=`; otherwise creating the iterator
  consumes the global RNG and resume is no longer exact (caught by test_train).
- ai.synthetic.make_events: `seed` draws events, `task_seed` fixes class prototypes. Splits
  must share task_seed or the task differs per split (this bug once gave chance accuracy).
- Don't name nn.Module attributes `type` (shadows Module.type()): heads use `type_head`.
- The old remote's Dependabot branches/PRs target the legacy code; they are stale.
- Preprocessed tiles are already normalised (float16, train-split mean/std in stats.json);
  model loaders must NOT normalise again. Labels: -1 = ignore everywhere.
- Sen1Floods11 Bolivia chips are in a separate held-out CSV; not in train/val/test by default.
- Sen2Fire/MARIDA are read straight from their zips; never extract into data/raw.
- results/*smoke* is git-ignored: smoke metrics are never results.
- When editing files from Python on this machine ALWAYS pass `encoding="utf-8"`
  (default is cp1252 and corrupts non-ASCII characters).
- Predictions with type != none and confidence >= 0.5 create an incident (contract updated).
- Identical predict requests are served from a 5-min cache (no duplicate incidents).
- Layout: Python packages `api/`, `pipeline/`, `ai/` at repo root (one pyproject); tests in
  `tests/`. Frontend in `frontend/` (Vite 8, React 19, TS 7, vitest 5).
- `.venv` uses Python 3.12 (3.14 also installed; don't use it: torch wheels).
- `data/` entirely git-ignored; big data lives on Drive.
- Old task IDs kept where their meaning was known (T53-T57, T68, T70, T75-T88, T37-T41
  repurposed as Colab jobs, T58-T67 AI/integration).
