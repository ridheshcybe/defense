# API contract v0.1

Base path `/api`. JSON everywhere. Times are ISO-8601 UTC. The frontend types in
`frontend/src/api/types.ts` and the backend models in `api/schemas.py` must match this file.

## Conventions
- **Auth**: `Authorization: Bearer <token>` on every route except `/api/health` and
  `/api/auth/login`. Missing or invalid → `401`. Role not allowed → `403`.
- **Errors**: `{"error": {"code": "<snake_case>", "message": "<human text>"}}`.
- **Rate limit**: 120 requests / minute / token (or IP if anonymous). Over → `429` with
  `Retry-After` header.

## Endpoints

| Method | Path | Roles | Description |
|---|---|---|---|
| GET | `/api/health` | public | `{status, version, model: {name, version, mock}}` |
| POST | `/api/auth/login` | public | body `{username, password}` → `{token, user}` |
| GET | `/api/me` | any | current `User` |
| GET | `/api/aois` | any | list `AOI` (responders: assigned only) |
| POST | `/api/aois` | analyst, admin | body `AOICreate` → `AOI` (201) |
| GET | `/api/aois/{id}` | any | `AOI` or 404 |
| GET | `/api/incidents` | any | query `aoi_id?, status?, min_severity?` → `Incident[]` (newest first) |
| GET | `/api/incidents/{id}` | any | `Incident` or 404 |
| PATCH | `/api/incidents/{id}` | analyst, responder, admin | body `{status}` → `Incident` |
| POST | `/api/inference/predict` | analyst, admin | body `PredictRequest` → `Prediction` |
| GET | `/api/models` | any | `ModelInfo[]` (registry) |
| WS | `/ws/incidents?token=…` | any | server → client `IncidentEvent` stream |

## Types

```ts
type Role = 'analyst' | 'responder' | 'decision_maker' | 'admin'
type Modality = 'HS' | 'MS' | 'RGB' | 'VID' | 'TXT'
type IncidentType = 'none' | 'wildfire' | 'flood' | 'oil_spill' | 'algal_bloom'
                  | 'industrial_plume' | 'landslide'
type IncidentStatus = 'open' | 'acknowledged' | 'resolved' | 'dismissed'

interface User { id: string; username: string; name: string; role: Role; aoi_ids: string[] }

interface AOI {
  id: string; name: string
  bbox: [number, number, number, number]   // [min_lon, min_lat, max_lon, max_lat]
  created_at: string
}
interface AOICreate { name: string; bbox: [number, number, number, number] }

interface Uncertainty { epistemic: number; aleatoric: number; total: number }  // 0..1

interface Incident {
  id: string; aoi_id: string
  incident_type: IncidentType
  severity: 0 | 1 | 2 | 3 | 4
  status: IncidentStatus
  confidence: number                       // 0..1, calibrated
  uncertainty: Uncertainty
  evidence: Partial<Record<Modality, number>>   // contribution weights, sum 1
  location: [number, number]               // [lon, lat]
  detected_at: string; updated_at: string
  summary: string
  model: { name: string; version: string; mock: boolean }
}

interface Observation {
  modality: Modality
  captured_at: string
  uri?: string                             // pointer to raw data
  features?: number[]                      // optional precomputed embedding
  text?: string                            // TXT only
}
interface PredictRequest { aoi_id: string; observations: Observation[] }  // 1..64 obs

interface Prediction {
  aoi_id: string
  incident_type: IncidentType
  probabilities: Record<IncidentType, number>   // sums to 1
  severity: 0 | 1 | 2 | 3 | 4
  confidence: number
  uncertainty: Uncertainty
  evidence: Partial<Record<Modality, number>>
  model: { name: string; version: string; mock: boolean }
  fallback: boolean                        // true if the real model failed and mock answered
  latency_ms: number
  incident_id?: string                     // set when an incident was recorded
}

interface ModelInfo {
  name: string; version: string; mock: boolean
  created_at: string; metrics_file?: string; data: 'real' | 'synthetic' | 'none'
}

interface IncidentEvent { type: 'incident.created' | 'incident.updated'; data: Incident }
// On connect the server first sends { type: 'hello', data: { user: string } }.
// Bad/missing token: socket closed with code 4401. Responders only get events for their AOIs.
```

## Mock inference rules (v0.1)
Deterministic from a hash of the request (same input → same output). Uncertainty is
higher with fewer observations, fewer distinct modalities, and older observations.
Always returns `model.mock = true`.

## Recording incidents
If a prediction's `incident_type` is not `none` and `confidence >= 0.5`, the backend
records an `Incident` (status `open`, location = AOI centre), returns its id as
`incident_id`, and broadcasts `incident.created` on `/ws/incidents`.

## Real model rules (v0.2, T65)
When `results/registry.json` has a production `fusion` entry (job T39), the served app
answers with it (`model.mock = false`, `model.version` = registry version); otherwise the mock
answers. Environment: `SENTINEL_MODEL=mock` forces the mock; `SENTINEL_REGISTRY` (default
`results/registry.json`), `SENTINEL_MODEL_NAME` (default `fusion`), `SENTINEL_MODEL_VERSION`
(default `production`; a number pins that version) and `SENTINEL_DATA_ROOT`
(default `data/processed`) configure it. Checkpoints whose bytes differ from the registry are
never served.
- Demo only (T90, docs/DEMO.md): when `SENTINEL_DEMO_SCENARIOS` names a scenario file,
  `GET /api/demo/scenarios` (any signed-in user) returns ready-made predict requests and
  `POST /api/demo/reset` (analyst, admin) restores the seeded store. Without it both are 404.
- Usable observations: `features` with length = model embedding dim (256), any modality; or
  `uri` for HS/MS pointing to a preprocessed tile (`.npz` with key `x`) relative to
  `SENTINEL_DATA_ROOT` (paths outside it are refused). TXT/RGB/VID without `features` are
  ignored (their encoders are not trained yet).
- No usable observation: the mock answers with `fallback = true` (not cached).
- `probabilities`: temperature-calibrated mean of 20 MC-dropout passes; `confidence` = top
  probability; `uncertainty`: epistemic (mutual information), aleatoric (expected entropy),
  total (predictive entropy), each divided by log(7).
- `evidence`: CLS attention per modality (last fusion layer), over the used observations.
- `severity`: no severity labels exist in the public training data, so it is a rule:
  0 for `none`, else `1 + floor(4 * confidence * (1 - uncertainty.total))`, max 4.
- `GET /api/models` returns the registry entry (`data` = `real` or `synthetic`).
