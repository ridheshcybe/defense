"""Ontology -> warehouse (T78): load the API's objects into the warehouse schema.

The schema (`api/warehouse_schema.sql`, also printed in docs/ONTOLOGY_WAREHOUSE.md) is
portable SQL. This module fills it from the in-memory `Store` and from prediction responses,
which is exactly the mapping a Postgres-backed repository will write at runtime. SQLite is
used for tests and for the demo export:

    python -m api.warehouse --out warehouse_demo.db      # seeded demo data -> SQLite file
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from api.schemas import INCIDENT_TYPES, MODALITIES, Incident, ModelInfo, ModelRef, PredictRequest
from api.store import Store

SCHEMA_FILE = Path(__file__).with_name("warehouse_schema.sql")

TYPE_LABEL = {"none": "No incident", "wildfire": "Wildfire", "flood": "Flood", "oil_spill": "Oil spill",
              "algal_bloom": "Algal bloom", "industrial_plume": "Industrial plume", "landslide": "Landslide"}
SEVERITY_LABEL = {0: "None", 1: "Low", 2: "Moderate", 3: "High", 4: "Critical"}
STATUS = {"open": (True, 0), "acknowledged": (True, 1), "resolved": (False, 2), "dismissed": (False, 3)}
MODALITY_NAME = {"HS": "Hyperspectral", "MS": "Multispectral", "RGB": "Camera stills", "VID": "Video",
                 "TXT": "News / text"}
ROLES = ("analyst", "responder", "decision_maker", "admin")


def ts(dt: datetime) -> str:
    """UTC ISO-8601 with fixed width, so text comparison = time order (SQLite)."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def connect(path: str | Path = ":memory:") -> sqlite3.Connection:
    con = sqlite3.connect(str(path))
    con.execute("PRAGMA foreign_keys = ON")
    return con


def create_schema(con: sqlite3.Connection) -> None:
    con.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
    con.executemany("INSERT INTO dim_incident_type VALUES (?, ?, ?)",
                    [(t, TYPE_LABEL[t], t != "none") for t in INCIDENT_TYPES])
    con.executemany("INSERT INTO dim_severity VALUES (?, ?)", list(SEVERITY_LABEL.items()))
    con.executemany("INSERT INTO dim_status VALUES (?, ?, ?)", [(k, a, o) for k, (a, o) in STATUS.items()])
    con.executemany("INSERT INTO dim_modality VALUES (?, ?)", [(m, MODALITY_NAME[m]) for m in MODALITIES])
    con.executemany("INSERT INTO dim_role VALUES (?)", [(r,) for r in ROLES])


def upsert_model(con: sqlite3.Connection, ref: ModelRef | ModelInfo, created_at: datetime,
                 data: str | None = None, stage: str | None = None, sha256: str | None = None,
                 metrics_file: str | None = None) -> None:
    data = data or getattr(ref, "data", None) or ("none" if ref.mock else "real")
    con.execute("INSERT OR IGNORE INTO model VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (ref.name, ref.version, ref.mock, data, stage, sha256,
                 metrics_file or getattr(ref, "metrics_file", None), ts(created_at)))


def upsert_registry(con: sqlite3.Connection, registry: dict) -> None:
    """results/registry.json -> model rows (one per version)."""
    for e in registry.get("models", []):
        con.execute("INSERT OR REPLACE INTO model VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (e["name"], str(e["version"]), False, "synthetic" if e["synthetic"] else "real", e["stage"],
                     e["checkpoint_sha256"], e["metrics_file"], ts(datetime.fromisoformat(e["created_at"]))))


def insert_incident(con: sqlite3.Connection, inc: Incident, prediction_id: str | None = None) -> None:
    upsert_model(con, inc.model, inc.detected_at)
    u = inc.uncertainty
    con.execute("INSERT INTO incident VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (inc.id, inc.aoi_id, inc.incident_type, inc.severity, inc.status, inc.confidence,
                 u.epistemic, u.aleatoric, u.total, inc.location[0], inc.location[1],
                 ts(inc.detected_at), ts(inc.updated_at), inc.summary, inc.model.name, inc.model.version,
                 prediction_id))
    con.executemany("INSERT INTO incident_evidence VALUES (?, ?, ?)",
                    [(inc.id, m, w) for m, w in inc.evidence.items()])
    # The store keeps only the current status: history = opened at detection (+ current change).
    con.execute("INSERT INTO incident_status_history VALUES (?, 'open', ?, NULL)", (inc.id, ts(inc.detected_at)))
    if inc.status != "open":
        con.execute("INSERT INTO incident_status_history VALUES (?, ?, ?, NULL)",
                    (inc.id, inc.status, ts(inc.updated_at)))


def export_store(store: Store, con: sqlite3.Connection) -> None:
    for a in store.aois.values():
        con.execute("INSERT INTO aoi VALUES (?, ?, ?, ?, ?, ?, ?)", (a.id, a.name, *a.bbox, ts(a.created_at)))
    for u in store.users.values():
        con.execute("INSERT INTO app_user VALUES (?, ?, ?, ?)", (u.id, u.username, u.name, u.role))
        con.executemany("INSERT INTO user_aoi VALUES (?, ?)", [(u.id, a) for a in u.aoi_ids])
    for inc in store.incidents.values():
        insert_incident(con, inc)


def obs_id(o) -> str:
    return hashlib.sha256(json.dumps(o.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()[:32]


def record_prediction(con: sqlite3.Connection, prediction_id: str, req: PredictRequest, out: dict,
                      requested_at: datetime, user_id: str | None = None) -> None:
    """One /api/inference/predict response (run_prediction output) -> prediction facts."""
    m = out["model"]
    upsert_model(con, ModelRef(**m), requested_at)
    u = out["uncertainty"]
    con.execute("INSERT INTO prediction VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (prediction_id, req.aoi_id, ts(requested_at), user_id, m["name"], m["version"], out["fallback"],
                 out["incident_type"], out["severity"], out["confidence"], u["epistemic"], u["aleatoric"],
                 u["total"], out["latency_ms"]))
    con.executemany("INSERT INTO prediction_probability VALUES (?, ?, ?)",
                    [(prediction_id, t, p) for t, p in out["probabilities"].items()])
    for o in req.observations:
        oid = obs_id(o)
        con.execute("INSERT OR IGNORE INTO observation VALUES (?, ?, ?, 'api', ?, ?, NULL, NULL, TRUE, NULL)",
                    (oid, req.aoi_id, o.modality, ts(o.captured_at), o.uri))
        con.execute("INSERT OR IGNORE INTO prediction_observation VALUES (?, ?)", (prediction_id, oid))


def main(argv: list[str] | None = None) -> None:
    from api.store import seeded_store
    ap = argparse.ArgumentParser(description="Export the seeded demo store to a SQLite warehouse")
    ap.add_argument("--out", default="warehouse_demo.db")
    ap.add_argument("--registry", help="also load results/registry.json model rows")
    a = ap.parse_args(argv)
    Path(a.out).unlink(missing_ok=True)
    con = connect(a.out)
    create_schema(con)
    export_store(seeded_store(), con)
    if a.registry and Path(a.registry).exists():
        upsert_registry(con, json.loads(Path(a.registry).read_text(encoding="utf-8")))
    con.commit()
    n = con.execute("SELECT COUNT(*) FROM incident").fetchone()[0]
    print(f"wrote {a.out}: {n} incidents")


if __name__ == "__main__":
    main()
