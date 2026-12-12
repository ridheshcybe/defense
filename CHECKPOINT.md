# CHECKPOINT

_Last updated: 2026-12-12 14:20 (after T53-T57; precautionary checkpoint, see HANDOFF.md)_

## How to test
- Dev servers: `.venv\Scripts\python -m uvicorn api.main:app --port 8000` and
  `npm --prefix frontend run dev` (Vite proxies /api and /ws to :8000).
- Backend: `.venv\Scripts\python -m pytest -q` (repo root)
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

## In progress
- Nothing.

## Waiting on user
- Push to a GitHub remote so CI runs (no remote configured).
- Fill configs/collectors.yaml with licensed webcams + RSS feeds (copy the .example).
- HySpecNet-11k (gated) manual download, when Phase 4 T50 reaches it.

## Next
- T71 DATASETS.md -> T50 dataset downloads (public only) -> T51 preprocessing + CPU smoke test
  -> T52 Colab preprocessing package -> Phase 5 AI (T58-T63 code, T37-T39 Colab jobs).
- Phase 2 docs leftovers (T75, T77, T78, T76, T71) can be done any time; they don't block code.

## Gotchas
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
