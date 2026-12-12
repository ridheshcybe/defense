# User questions -> SQL (T77)

_v0.1, 2026-12-13. Schema: `ONTOLOGY_WAREHOUSE.md` (`api/warehouse_schema.sql`)._

Each question a role asks (spec section 3) mapped to the screen or endpoint that answers it
in v0.1 and to the SQL that answers it from the warehouse. Every query is portable
(PostgreSQL and SQLite) and takes `:name` parameters; time windows (`:since`) are computed by
the application as UTC timestamps (`api.warehouse.ts`). `tests/test_warehouse.py` runs
every block below on SQLite against the seeded demo data and checks the answers, so the
SQL here cannot drift from the schema.

**Access rule.** Queries for a responder must always join `user_aoi` (Q6) or filter by
the AOIs the API allows; the warehouse itself has no row-level security in v0.1. On
PostgreSQL, add RLS policies on `incident` and `aoi` keyed by `user_aoi` before giving
users direct SQL access.

## Analyst: "Is this real, and why?"

### Q1. Which incidents are active in this area, worst first?
Screen: Analyst view, incident list filtered by AOI. API: `GET /api/incidents?aoi_id=`.
```sql
-- name: q1_active_incidents_in_aoi
SELECT i.incident_id, i.incident_type, s.label AS severity, i.status,
       i.confidence, i.total_uncertainty, i.detected_at
FROM incident i
JOIN dim_severity s ON s.level = i.severity
JOIN dim_status st ON st.code = i.status
WHERE i.aoi_id = :aoi_id AND st.is_active = TRUE
ORDER BY i.severity DESC, i.detected_at DESC;
```

### Q2. Why does the system think so? Which sources carried the decision?
Screen: Analyst view, "Evidence by source". API: `Incident.evidence`.
```sql
-- name: q2_evidence_for_incident
SELECT m.name AS source, e.weight
FROM incident_evidence e
JOIN dim_modality m ON m.code = e.modality
WHERE e.incident_id = :incident_id
ORDER BY e.weight DESC;
```

### Q3. Which active incidents are too uncertain to act on without checking?
Screen: Decision view KPI "need verification" (same 0.5 threshold as the UI's "Highly uncertain").
```sql
-- name: q3_needs_verification
SELECT i.incident_id, a.name AS area, i.incident_type, i.total_uncertainty,
       i.epistemic, i.aleatoric,
       CASE WHEN i.epistemic >= i.aleatoric THEN 'model does not know (get more data)'
            ELSE 'data is ambiguous (verify on the ground)' END AS main_reason
FROM incident i
JOIN aoi a ON a.aoi_id = i.aoi_id
JOIN dim_status st ON st.code = i.status
WHERE st.is_active = TRUE AND i.total_uncertainty >= 0.5
ORDER BY i.total_uncertainty DESC;
```

### Q4. How often were past warnings false alarms, by confidence band?
Not in the v0.1 UI. Closed incidents only; `dismissed` counts as a false alarm. Checks
whether confidence means what it says (a calibration check on live data).
```sql
-- name: q4_false_alarms_by_confidence
SELECT CASE WHEN confidence < 0.5 THEN '0.0-0.5'
            WHEN confidence < 0.7 THEN '0.5-0.7'
            WHEN confidence < 0.9 THEN '0.7-0.9'
            ELSE '0.9-1.0' END AS confidence_band,
       COUNT(*) AS closed_incidents,
       SUM(CASE WHEN status = 'dismissed' THEN 1 ELSE 0 END) AS dismissed,
       1.0 * SUM(CASE WHEN status = 'dismissed' THEN 1 ELSE 0 END) / COUNT(*) AS false_alarm_rate
FROM incident
WHERE status IN ('resolved', 'dismissed')
GROUP BY 1
ORDER BY 1;
```

### Q5. Who changed this incident, and when?
Not in the v0.1 UI (audit). See the history gap noted in `ONTOLOGY_WAREHOUSE.md`.
```sql
-- name: q5_status_history
SELECT h.changed_at, h.status, COALESCE(u.name, 'system') AS changed_by
FROM incident_status_history h
LEFT JOIN app_user u ON u.user_id = h.changed_by
WHERE h.incident_id = :incident_id
ORDER BY h.changed_at;
```

## Field responder: "Where do I go and what do I expect?"

### Q6. What is active in my areas, worst first, and where exactly?
Screen: Responder view ("Highest priority" card + list). API: `GET /api/incidents` as responder.
```sql
-- name: q6_my_active_incidents
SELECT i.incident_id, a.name AS area, i.incident_type, s.label AS severity,
       i.lat, i.lon, i.total_uncertainty, i.detected_at
FROM incident i
JOIN user_aoi ua ON ua.aoi_id = i.aoi_id AND ua.user_id = :user_id
JOIN aoi a ON a.aoi_id = i.aoi_id
JOIN dim_severity s ON s.level = i.severity
JOIN dim_status st ON st.code = i.status
WHERE st.is_active = TRUE
ORDER BY i.severity DESC, i.detected_at DESC;
```

## Decision maker: "What needs a decision now?"

### Q7. How many active incidents are there at each severity?
Screen: Decision view KPI tiles. Severities with no incident still return a row (0).
```sql
-- name: q7_active_by_severity
SELECT s.level, s.label, COUNT(i.incident_id) AS active_incidents
FROM dim_severity s
LEFT JOIN incident i
       ON i.severity = s.level
      AND i.status IN (SELECT code FROM dim_status WHERE is_active = TRUE)
WHERE s.level >= 1
GROUP BY s.level, s.label
ORDER BY s.level DESC;
```

### Q8. What kinds of incident appeared since a given time?
Screen: PDF brief (period summary). `:since` e.g. 24 hours before now.
```sql
-- name: q8_new_incidents_by_type
SELECT t.label AS incident_type, COUNT(*) AS new_incidents, MAX(i.severity) AS worst_severity
FROM incident i
JOIN dim_incident_type t ON t.code = i.incident_type
WHERE i.detected_at >= :since
GROUP BY t.label
ORDER BY new_incidents DESC, t.label;
```

### Q9. Which incidents came from a trained model on real data (safe to report)?
Screen: PDF brief warns about mock results. Mock and synthetic-data models are excluded.
```sql
-- name: q9_reportable_incidents
SELECT i.incident_id, i.incident_type, i.severity, i.confidence,
       i.model_name, i.model_version
FROM incident i
JOIN model m ON m.model_name = i.model_name AND m.version = i.model_version
WHERE m.mock = FALSE AND m.data = 'real'
ORDER BY i.detected_at DESC;
```

## Administrator: "Is the system healthy?"

### Q10. Per model, how often did the trained model fall back, and how fast was it?
Screen: Admin view (model table). Relevant once predictions are persisted.
```sql
-- name: q10_model_health
SELECT p.model_name, p.model_version, COUNT(*) AS predictions,
       SUM(CASE WHEN p.fallback = TRUE THEN 1 ELSE 0 END) AS fallbacks,
       AVG(p.latency_ms) AS mean_latency_ms
FROM prediction p
WHERE p.requested_at >= :since
GROUP BY p.model_name, p.model_version
ORDER BY predictions DESC;
```
Note: a fallback answer is stored under the model that answered (the mock), so the
trained model's fallback rate is `mock fallbacks / (trained predictions + mock fallbacks)`.

### Q11. What is the p95 latency per model (target: `LATENCY.md`)?
Nearest-rank percentile with window functions (portable; on PostgreSQL
`percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)` is equivalent up to interpolation).
```sql
-- name: q11_p95_latency
WITH ranked AS (
    SELECT model_name, model_version, latency_ms,
           ROW_NUMBER() OVER (PARTITION BY model_name, model_version ORDER BY latency_ms) AS rn,
           COUNT(*) OVER (PARTITION BY model_name, model_version) AS n
    FROM prediction
    WHERE requested_at >= :since
)
SELECT model_name, model_version, n AS predictions, latency_ms AS p95_latency_ms
FROM ranked
WHERE rn = (95 * n + 99) / 100
ORDER BY model_name, model_version;
```

### Q12. Which areas have had no fresh data from a source since a given time?
Data-source health. Lists every AOI x modality whose latest usable observation is older
than `:since` or missing.
```sql
-- name: q12_stale_sources
SELECT a.aoi_id, a.name AS area, m.code AS modality, MAX(o.captured_at) AS last_observation
FROM aoi a
CROSS JOIN dim_modality m
LEFT JOIN observation o
       ON o.aoi_id = a.aoi_id AND o.modality = m.code AND o.quality_ok = TRUE
GROUP BY a.aoi_id, a.name, m.code
HAVING MAX(o.captured_at) IS NULL OR MAX(o.captured_at) < :since
ORDER BY a.aoi_id, m.code;
```

## Not answered by SQL
- "What will happen next?" (forecasting) is out of scope for v0.1.
- Questions about the raw imagery or article text go to `data/raw` via `observation.uri`.
