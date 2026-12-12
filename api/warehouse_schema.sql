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
