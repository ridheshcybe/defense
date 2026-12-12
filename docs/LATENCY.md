# Live inference latency (T67)

Target (docs/SENTINELFUSION_SPEC.md, non-functional): `POST /api/inference/predict`
p95 < 500 ms on CPU for the mock, < 1.5 s for the real model.

## How it is measured
`python -m api.bench` runs the real FastAPI app in-process (routing, auth, validation,
predictor, incident recording, response model; no network) and times 50 requests per
scenario from the client after 3 warm-up requests. Every request differs, so the predict
cache never answers. `predictor_ms` is the server's own `latency_ms` (predictor only).

Without `--registry` it builds a throwaway registry with the **production architecture**
(fusion d=256, depth 4, 8 heads; encoder d=256, patch 8, depth 4) and **random weights**:
latency does not depend on the weights, so this is valid before training finishes. It is
not an accuracy result. After the Colab chain, re-run against the trained model:

    python -m api.bench --registry results/registry.json --data-root data/processed

Tiles use production shapes: MS 13x128x128 (Sentinel-2 + aerosol), HS 200x16x16
(Indian Pines). 20 MC-dropout passes per request.

## Results (2026-12-13, local CPU, Intel 24 logical cores, torch 2.15 CPU)
Request time from the client, ms. Files: `results/latency_api.json` (16 threads, torch
default) and `results/latency_api_1thread.json` (`--threads 1`).

| Scenario | p50 (16 thr) | p95 (16 thr) | p50 (1 thr) | p95 (1 thr) | Target p95 |
|---|---|---|---|---|---|
| Mock, 3 observations | 3.1 | 3.6 | 3.1 | 3.4 | 500 |
| Real, 8 precomputed embeddings | 104.8 | 121.1 | 71.8 | 75.6 | 1500 |
| Real, 1 MS tile | 128.7 | 148.9 | 229.0 | 232.9 | 1500 |
| Real, 1 HS tile | 92.9 | 105.6 | 65.6 | 68.7 | 1500 |
| Real, 8 tiles (4 MS + 4 HS) | 273.0 | 306.6 | 790.1 | 801.6 | 1500 |
| Text only (falls back to mock) | 4.1 | 5.2 | 3.1 | 3.6 | 500 |

All scenarios meet the target, also on a single thread (worst case 0.80 s).

## Notes
- Cost is dominated by the 20 MC-dropout passes of the fusion model and by encoding MS
  tiles (128x128); embeddings-only requests are cheapest. Small models gain nothing from
  many threads (embeddings-only is faster on 1 thread), tile encoding does.
- Inference is serialised by a lock in RealPredictor (MC dropout toggles module state), so
  throughput on one worker is about 1 / p50. Scale with more uvicorn workers (each loads
  the model: 11.0 M parameters, about 44 MB in float32) rather than threads per request.
- Expected declines (no usable observation) fall back to the mock in ~4 ms and are logged
  as one INFO line, not a traceback.
