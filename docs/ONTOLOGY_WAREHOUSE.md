# Ontology -> warehouse mapping (T78)

_v0.1, 2026-12-13. Ontology: `SENTINELFUSION_SPEC.md` section 2. Types: `API_CONTRACT.md`._

v0.1 serves from an in-memory store. This is the warehouse the store is replaced by
(spec section 4: "swap for Postgres/PostGIS later") and the schema analytics queries run
against (`QUERY_SQL_MAPPINGS.md`). It is executable today:

- DDL: `api/warehouse_schema.sql` (reproduced below; a test keeps the two identical).
- Loader: `api/warehouse.py` maps API objects to rows (`export_store`, `record_prediction`,
  `upsert_registry`). `python -m api.warehouse --out warehouse_demo.db` exports the seeded
  demo data to SQLite.
- `tests/test_warehouse.py` builds the schema on SQLite, loads the demo store, a registry
  and predictions, and checks constraints and every query in `QUERY_SQL_MAPPINGS.md`.

## Design
- **Star-like layout.** Closed vocabularies of the ontology are dimension tables
  (`dim_*`), so a value outside the ontology is rejected by a foreign key, not only by the
  API. Facts: `prediction` (every model answer, also the ones that created no incident),
  `incident`, their child tables, and `incident_status_history`.
- **Portable SQL.** Runs unchanged on PostgreSQL 14+ and SQLite 3.35+ (tests). Time
  windows are passed as parameters (`:since`, `:now`) computed by the application, never
  with dialect date functions. Placeholders are `:name` (sqlite3, SQLAlchemy `text()`); with
  psycopg write `%(name)s`.
- **Time.** All timestamps UTC. SQLite stores fixed-width ISO-8601 text
  (`2026-12-12T10:00:00.000000Z`, `api.warehouse.ts`), which sorts in time order; PostgreSQL
  uses `TIMESTAMP` (declare `TIMESTAMPTZ` when migrating, see below).
- **Uncertainty is flattened** into `epistemic`, `aleatoric`, `total_uncertainty` columns
  (always queried together, fixed set), while **evidence** and **probabilities** are child
  tables (one row per modality / type) because questions filter and aggregate over them.
- **Model identity on every fact** (`model_name`, `model_version` -> `model`), so mock
  and synthetic-data results can always be excluded (`model.mock`, `model.data`).
- **Raw data stays out.** `observation` holds metadata and a `uri` + `sha256` pointer into
  the write-once `data/raw` store, never pixels or article text.

## Ontology field -> column
| Ontology / contract field | Table.column | Notes |
|---|---|---|
| `incident_type` | `incident.incident_type`, `prediction.incident_type` -> `dim_incident_type.code` | `dim_incident_type.is_incident` false only for `none` |
| `severity` 0-4 | `incident.severity`, `prediction.severity` -> `dim_severity.level` | label in `dim_severity.label` |
| `status` | `incident.status` -> `dim_status.code`; changes in `incident_status_history` | `dim_status.is_active` = open/acknowledged |
| `confidence` | `incident.confidence`, `prediction.confidence` | CHECK 0..1 |
| `uncertainty.{epistemic,aleatoric,total}` | `*.epistemic`, `*.aleatoric`, `*.total_uncertainty` | CHECK 0..1 each |
| `evidence{modality: weight}` | `incident_evidence(incident_id, modality, weight)` | weights sum to 1 per incident |
| `probabilities{type: p}` | `prediction_probability(prediction_id, incident_type, probability)` | sum to 1 per prediction |
| `Modality` | `dim_modality.code` | HS, MS, RGB, VID, TXT |
| `Role` | `dim_role.code`, `app_user.role` | |

## API object -> tables
| API object | Rows written | Loader |
|---|---|---|
| `AOI {id, name, bbox, created_at}` | `aoi` (bbox -> `min_lon, min_lat, max_lon, max_lat`) | `export_store` |
| `User {id, username, name, role, aoi_ids}` | `app_user` + one `user_aoi` per AOI id | `export_store` |
| `Incident` | `incident` + `incident_evidence` + `incident_status_history` (+ `model`) | `insert_incident` |
| `Incident.location [lon, lat]` | `incident.lon`, `incident.lat` | |
| `Incident.model {name, version, mock}` | `incident.model_name/model_version` -> `model` | `upsert_model` |
| `PredictRequest` + `Prediction` | `prediction`, `prediction_probability`, `observation` (+ `prediction_observation`) | `record_prediction` |
| `Prediction.incident_id` | `incident.prediction_id` (reverse link) | |
| `ModelInfo` / `results/registry.json` entry | `model` (`stage`, `checkpoint_sha256`, `metrics_file`, `data`) | `upsert_registry` |
| Collector record (spec section 6) | `observation` (`quality_ok` + `quality_json`) | collectors (future) |

Not stored: passwords and tokens (auth stays in the API), raw imagery, article text.

## Known gaps in v0.1 data
- The in-memory store keeps only an incident's current status, so the exported history is
  "opened at `detected_at`" plus the current status at `updated_at`, with `changed_by`
  NULL. A Postgres repository should append a history row on every PATCH with the user.
- Predictions are not persisted by the v0.1 API; `record_prediction` is the mapping to use
  when they are (one call per `/api/inference/predict` response, also for fallbacks).
- Observations sent to predict carry no id; `api.warehouse.obs_id` uses a content hash.

## Migration to PostgreSQL + PostGIS
1. Run the DDL as is, then `ALTER TABLE ... ALTER COLUMN ... TYPE TIMESTAMPTZ` for the
   timestamp columns and `quality_json TYPE JSONB`.
2. `CREATE EXTENSION postgis;` and add generated geometry columns:
   `ALTER TABLE aoi ADD COLUMN geom geometry(Polygon, 4326) GENERATED ALWAYS AS
   (ST_MakeEnvelope(min_lon, min_lat, max_lon, max_lat, 4326)) STORED;` and
   `ALTER TABLE incident ADD COLUMN geom geometry(Point, 4326) GENERATED ALWAYS AS
   (ST_SetSRID(ST_MakePoint(lon, lat), 4326)) STORED;` with GiST indexes. The lon/lat
   columns stay the source of truth, so the portable queries keep working.
3. Partition `prediction` by month on `requested_at` once it grows beyond a few million rows.

## DDL
```sql
-- SentinelFusion warehouse v0.1 (T78). Portable SQL: runs on PostgreSQL 14+ and SQLite 3.35+.
-- Timestamps are UTC. In SQLite they are stored as ISO-8601 text, which sorts correctly.
-- Spatial data uses WGS84 lon/lat columns. PostGIS upgrade: docs/ONTOLOGY_WAREHOUSE.md.

-- Dimensions: the ontology's closed vocabularies (SENTINELFUSION_SPEC.md section 2).
CREATE TABLE dim_incident_type (
    code        VARCHAR(32) PRIMARY KEY,
    label       VARCHAR(64) NOT NULL,
    is_incident BOOLEAN     NOT NULL          -- false only for 'none'
);
CREATE TABLE dim_severity (
    level INTEGER     PRIMARY KEY CHECK (level BETWEEN 0 AND 4),
    label VARCHAR(16) NOT NULL
);
CREATE TABLE dim_status (
    code      VARCHAR(16) PRIMARY KEY,
    is_active BOOLEAN     NOT NULL,           -- open, acknowledged
    ordinal   INTEGER     NOT NULL
);
CREATE TABLE dim_modality (
    code VARCHAR(8)  PRIMARY KEY,
    name VARCHAR(32) NOT NULL
);
CREATE TABLE dim_role (
    code VARCHAR(16) PRIMARY KEY
);

-- Entities.
CREATE TABLE aoi (
    aoi_id     VARCHAR(32)  PRIMARY KEY,
    name       VARCHAR(120) NOT NULL,
    min_lon    DOUBLE PRECISION NOT NULL CHECK (min_lon BETWEEN -180 AND 180),
    min_lat    DOUBLE PRECISION NOT NULL CHECK (min_lat BETWEEN -90 AND 90),
    max_lon    DOUBLE PRECISION NOT NULL CHECK (max_lon BETWEEN -180 AND 180),
    max_lat    DOUBLE PRECISION NOT NULL CHECK (max_lat BETWEEN -90 AND 90),
    created_at TIMESTAMP    NOT NULL,
    CHECK (min_lon < max_lon AND min_lat < max_lat)
);
CREATE TABLE app_user (
    user_id  VARCHAR(32)  PRIMARY KEY,
    username VARCHAR(64)  NOT NULL UNIQUE,
    name     VARCHAR(120) NOT NULL,
    role     VARCHAR(16)  NOT NULL REFERENCES dim_role (code)
);
CREATE TABLE user_aoi (                       -- responders only see these AOIs
    user_id VARCHAR(32) NOT NULL REFERENCES app_user (user_id),
    aoi_id  VARCHAR(32) NOT NULL REFERENCES aoi (aoi_id),
    PRIMARY KEY (user_id, aoi_id)
);
CREATE TABLE model (                          -- results/registry.json entries + the mock
    model_name        VARCHAR(64) NOT NULL,
    version           VARCHAR(32) NOT NULL,
    mock              BOOLEAN     NOT NULL,
    data              VARCHAR(16) NOT NULL CHECK (data IN ('real', 'synthetic', 'none')),
    stage             VARCHAR(16),            -- candidate | production | archived (registry)
    checkpoint_sha256 CHAR(64),
    metrics_file      VARCHAR(255),
    created_at        TIMESTAMP   NOT NULL,
    PRIMARY KEY (model_name, version)
);
CREATE TABLE observation (                    -- one collected record (spec section 6)
    obs_id       VARCHAR(64)  PRIMARY KEY,
    aoi_id       VARCHAR(32)  NOT NULL REFERENCES aoi (aoi_id),
    modality     VARCHAR(8)   NOT NULL REFERENCES dim_modality (code),
    source       VARCHAR(64)  NOT NULL,
    captured_at  TIMESTAMP    NOT NULL,
    uri          VARCHAR(512),
    sha256       CHAR(64),
    bytes        BIGINT,
    quality_ok   BOOLEAN      NOT NULL,
    quality_json TEXT                         -- JSONB on PostgreSQL
);

-- Facts.
CREATE TABLE prediction (                     -- every POST /api/inference/predict answer
    prediction_id     VARCHAR(40) PRIMARY KEY,
    aoi_id            VARCHAR(32) NOT NULL REFERENCES aoi (aoi_id),
    requested_at      TIMESTAMP   NOT NULL,
    requested_by      VARCHAR(32) REFERENCES app_user (user_id),
    model_name        VARCHAR(64) NOT NULL,
    model_version     VARCHAR(32) NOT NULL,
    fallback          BOOLEAN     NOT NULL,
    incident_type     VARCHAR(32) NOT NULL REFERENCES dim_incident_type (code),
    severity          INTEGER     NOT NULL REFERENCES dim_severity (level),
    confidence        DOUBLE PRECISION NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    epistemic         DOUBLE PRECISION NOT NULL CHECK (epistemic BETWEEN 0 AND 1),
    aleatoric         DOUBLE PRECISION NOT NULL CHECK (aleatoric BETWEEN 0 AND 1),
    total_uncertainty DOUBLE PRECISION NOT NULL CHECK (total_uncertainty BETWEEN 0 AND 1),
    latency_ms        DOUBLE PRECISION NOT NULL,
    FOREIGN KEY (model_name, model_version) REFERENCES model (model_name, version)
);
CREATE TABLE prediction_probability (
    prediction_id VARCHAR(40) NOT NULL REFERENCES prediction (prediction_id),
    incident_type VARCHAR(32) NOT NULL REFERENCES dim_incident_type (code),
    probability   DOUBLE PRECISION NOT NULL CHECK (probability BETWEEN 0 AND 1),
    PRIMARY KEY (prediction_id, incident_type)
);
CREATE TABLE prediction_observation (         -- which observations a prediction used
    prediction_id VARCHAR(40) NOT NULL REFERENCES prediction (prediction_id),
    obs_id        VARCHAR(64) NOT NULL REFERENCES observation (obs_id),
    PRIMARY KEY (prediction_id, obs_id)
);
CREATE TABLE incident (
    incident_id       VARCHAR(32)  PRIMARY KEY,
    aoi_id            VARCHAR(32)  NOT NULL REFERENCES aoi (aoi_id),
    incident_type     VARCHAR(32)  NOT NULL REFERENCES dim_incident_type (code),
    severity          INTEGER      NOT NULL REFERENCES dim_severity (level),
    status            VARCHAR(16)  NOT NULL REFERENCES dim_status (code),
    confidence        DOUBLE PRECISION NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    epistemic         DOUBLE PRECISION NOT NULL CHECK (epistemic BETWEEN 0 AND 1),
    aleatoric         DOUBLE PRECISION NOT NULL CHECK (aleatoric BETWEEN 0 AND 1),
    total_uncertainty DOUBLE PRECISION NOT NULL CHECK (total_uncertainty BETWEEN 0 AND 1),
    lon               DOUBLE PRECISION NOT NULL,
    lat               DOUBLE PRECISION NOT NULL,
    detected_at       TIMESTAMP    NOT NULL,
    updated_at        TIMESTAMP    NOT NULL,
    summary           VARCHAR(500) NOT NULL,
    model_name        VARCHAR(64)  NOT NULL,
    model_version     VARCHAR(32)  NOT NULL,
    prediction_id     VARCHAR(40)  REFERENCES prediction (prediction_id),   -- NULL for seeded demo rows
    FOREIGN KEY (model_name, model_version) REFERENCES model (model_name, version)
);
CREATE TABLE incident_evidence (
    incident_id VARCHAR(32) NOT NULL REFERENCES incident (incident_id),
    modality    VARCHAR(8)  NOT NULL REFERENCES dim_modality (code),
    weight      DOUBLE PRECISION NOT NULL CHECK (weight BETWEEN 0 AND 1),
    PRIMARY KEY (incident_id, modality)
);
CREATE TABLE incident_status_history (        -- append-only audit trail of status changes
    incident_id VARCHAR(32) NOT NULL REFERENCES incident (incident_id),
    status      VARCHAR(16) NOT NULL REFERENCES dim_status (code),
    changed_at  TIMESTAMP   NOT NULL,
    changed_by  VARCHAR(32) REFERENCES app_user (user_id),             -- NULL = system
    PRIMARY KEY (incident_id, changed_at, status)
);

CREATE INDEX ix_incident_aoi_status ON incident (aoi_id, status);
CREATE INDEX ix_incident_detected ON incident (detected_at);
CREATE INDEX ix_prediction_model_time ON prediction (model_name, model_version, requested_at);
CREATE INDEX ix_observation_aoi_time ON observation (aoi_id, modality, captured_at);
```
