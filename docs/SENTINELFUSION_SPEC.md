# SentinelFusion — Specification v0.1

_Status: draft v0.1, 2026-12-12. Written from scratch (no prior spec existed in the repo)._

## 1. Purpose
SentinelFusion detects and characterises environmental and industrial incidents for an
area of interest (AOI) by fusing five observation modalities, and tells each user role
what is happening, how severe it is, and **how sure the system is**.

Modalities:

| Code | Modality | Typical source | Cadence |
|---|---|---|---|
| HS | Hyperspectral imagery (100–300 bands) | HYPSO-1, Wyvern open data, EnMAP-class | days–weeks |
| MS | Multispectral imagery (≈13 bands) | Sentinel-2 L2A | ~5 days |
| RGB | Still images | public webcams, drone stills | minutes |
| VID | Short video clips | public webcams | minutes |
| TXT | News / reports text | news feeds (RSS) | minutes–hours |

## 2. Incident ontology (v0.1)

| Field | Values |
|---|---|
| `incident_type` | `none`, `wildfire`, `flood`, `oil_spill`, `algal_bloom`, `industrial_plume`, `landslide` |
| `severity` | 0 none · 1 low · 2 moderate · 3 high · 4 critical |
| `status` | `open` → `acknowledged` → `resolved` (or `dismissed`) |
| `confidence` | top-class calibrated probability, 0–1 |
| `uncertainty` | `epistemic`, `aleatoric`, `total` (0–1, higher = less sure) |
| `evidence` | per-modality contribution weights summing to 1 |

The warehouse mapping is in `ONTOLOGY_WAREHOUSE.md`.

## 3. Users and roles (RBAC)

| Role | Main question | Can |
|---|---|---|
| `analyst` | "Is this real, and why?" | view all, inspect evidence, create AOIs, change incident status, run inference |
| `responder` | "Where do I go and what do I expect?" | view assigned AOIs, acknowledge/resolve incidents |
| `decision_maker` | "What needs a decision now?" | view summaries, export PDF briefs |
| `admin` | "Is the system healthy?" | everything + users, models, data-source health |

Each role has its own frontend view (4 views), sharing one Leaflet map component.

## 4. System architecture

```
collectors (satellite / webcam / news) ──► data/raw (immutable) ──► preprocessing
      │ quality rules + manifest                                     │ tiles, normalise, splits
      ▼                                                              ▼
  FastAPI backend ◄──── model registry ◄──── Colab training (encoders → fusion → heads)
      │  REST + WebSocket
      ▼
  React frontend (4 role views, map, uncertainty UI, onboarding, PDF export)
```

- **Backend**: FastAPI, Python 3.12. In-memory store for v0.1 behind a repository
  interface (swap for Postgres/PostGIS later). Token auth (HMAC-signed), per-role checks,
  per-client rate limiting, response caching, uniform error envelope, model fallback.
- **Frontend**: React + TypeScript + Vite, Leaflet map, vitest.
- **Inference**: `/api/inference/predict`. v0.1 is a deterministic **mock** that obeys the
  same contract as the real model; the response always says `model.mock = true` until a
  trained checkpoint from `results/` is registered.

## 5. AI pipeline

1. **Per-modality encoders** → one embedding (d = 256) per observation.
   - HS: spectral 1-D conv + spatial 2-D conv stem, patch tokens, small transformer.
   - MS: same family as HS with 13-band input (shares code).
   - RGB: small CNN (ResNet-18 class); VID: frame encoder + temporal mean/attention.
   - TXT: sentence-embedding model (frozen) + linear projection.
2. **Fusion transformer with temporal decay**: tokens = [CLS] + one token per observation
   (embedding + modality embedding + AOI-relative time). The attention logit between
   tokens i and j gets a bias `-λ_m · |t_i − t_j|` (λ learned per modality, ≥ 0), so stale
   observations count less.
3. **Heads** on [CLS]: incident-type classifier, severity (ordinal), aleatoric variance.
   Epistemic uncertainty = MC-dropout variance (T = 20 passes). Post-hoc temperature
   scaling on the validation split for calibration.
4. **Evaluation**: macro-F1, ROC-AUC (one-vs-rest), ECE (15 bins), p50/p95 latency
   (CPU and GPU), and ablations per removed modality and with temporal decay off.
5. **Model registry**: `results/registry.json`: name, version, config hash, git commit,
   dataset manifest hash, metrics file.

### Data reality check (important for honesty)
Public HS/MS datasets (Indian Pines, Salinas, MDAS, Ticino, HYPSO-1, Wyvern) are mainly
**land-cover / scene** data, not labelled incidents. Plan:
- Encoders are pre-trained on those (supervised land-cover + self-supervised masked
  band reconstruction).
- Incident heads need incident-labelled data. Candidate public sources: Sen1Floods11
  (flood), CaBuAr / Sen2Fire (burn/fire), MARIDA (marine debris / oil-like). Their
  suitability is logged in `DATASETS.md`. Until real labels exist, incident-head runs on
  synthetic labels are **pipeline checks only** and are labelled `synthetic` everywhere.

## 6. Data pipeline
- Collectors run in `--dry-run` mode without keys (write a fixture-backed record).
- Each record: `source, modality, aoi_id, captured_at, uri, sha256, bytes, quality{...}`.
- Data-quality rules: cloud fraction (MS/HS), dead/NaN band fraction, timestamp sanity,
  duplicate hash, text language + length, image blur/darkness.
- `manifest.csv` per processed dataset: `sample_id, dataset, split, path, modality, label, …`.
- Splits are spatially blocked (tile-level) to avoid leakage between neighbouring pixels.

## 7. Non-functional targets (v0.1)
- `/api/inference/predict` p95 < 500 ms on CPU for the mock, < 1.5 s for the real model.
- Frontend usable at 1280×720 and on a tablet.
- All tests pass in CI before merge.

## 8. Out of scope for v0.1
Real user management (demo users are seeded), persistent database, push notifications,
commercial imagery.
