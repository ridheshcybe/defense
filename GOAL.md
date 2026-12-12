# Goal: build all of SentinelFusion, in this order

Task IDs refer to rows in `docs/SENTINELFUSION_TASKS.tsv`.

1. Foundation: T80 git init (DONE), vitest `._*` exclude, CI, `docs/` skeleton.
2. Bootstrap docs: spec v0.1, `API_CONTRACT.md`, regenerated TSV.
3. Backend and frontend: FastAPI, plus React with four role views, RBAC, Leaflet map,
   onboarding wizard, confidence UI, and PDF export. The mock `/api/inference/predict`
   is built first.
4. Data pipeline:
   - Collectors for satellite, webcam and news, with data-quality rules and a manifest.
   - Dataset download and preprocessing scripts (tiling, normalization,
     train/val/test split) with a CPU smoke test.
5. AI pipeline (Colab jobs):
   - Per-modality encoders.
   - Fusion transformer.
   - Incident and uncertainty heads.
   - Evaluation (F1, ECE, latency).
6. Live wiring: replace the mock with the trained model, behind the same API contract.
   Starts once real checkpoints exist in `results/`.
7. Paper 1: literature matrix, `main.tex`, and tables filled only from `results/*.json`.

Record the test commands for backend and frontend in CHECKPOINT.md.

## Done by the user (not automatable)
- Run Colab notebooks ("Run all"), confirm the GPU cell shows a GPU.
- Copy `results/<job>_metrics.json` from Drive back into the repo.
- Manual download of gated datasets (HySpecNet-11k).
- GitHub remote, Projects board, read-only token for Colab clones, any API keys.
