"""T77/T78: warehouse schema, loader, and every documented query, on SQLite."""
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from api.inference import MockPredictor, run_prediction
from api.schemas import Incident, ModelRef, PredictRequest, Uncertainty
from api.store import seeded_store
from api.warehouse import SCHEMA_FILE, connect, create_schema, export_store, insert_incident, main, \
    record_prediction, ts, upsert_registry

DOCS = Path(__file__).resolve().parents[1] / "docs"
NOW = datetime.now(timezone.utc)
FUSION = ModelRef(name="fusion", version="1", mock=False)
# seeded ids come from a counter shared with AOIs: look them up by type
SEED = {i.incident_type: i.id for i in seeded_store().incidents.values()}
ALGAL, FLOOD, PLUME = SEED["algal_bloom"], SEED["flood"], SEED["industrial_plume"]


def doc_queries() -> dict[str, str]:
    text = (DOCS / "QUERY_SQL_MAPPINGS.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```sql\n(.*?)```", text, re.S)
    return {re.search(r"-- name: (\S+)", b).group(1): b for b in blocks}


@pytest.fixture()
def wh():
    store = seeded_store()
    store.update_incident_status(PLUME, "dismissed")      # plume, conf 0.48
    store.update_incident_status(FLOOD, "resolved")       # flood, conf 0.67
    con = connect()
    create_schema(con)
    export_store(store, con)
    upsert_registry(con, {"schema": 1, "models": [{
        "name": "fusion", "version": 1, "synthetic": False, "stage": "production", "checkpoint_sha256": "a" * 64,
        "metrics_file": "results/fusion_eval_metrics.json", "created_at": NOW.isoformat()}]})
    insert_incident(con, Incident(
        id="inc_0009", aoi_id="aoi_0002", incident_type="flood", severity=4, status="open", confidence=0.9,
        uncertainty=Uncertainty(epistemic=0.5, aleatoric=0.2, total=0.7), evidence={"MS": 1.0},
        location=(8.9, 45.3), detected_at=NOW, updated_at=NOW, summary="trained model test row", model=FUSION))
    mock_out = run_prediction(MockPredictor(), PredictRequest(aoi_id="aoi_0001", observations=[
        {"modality": "MS", "captured_at": (NOW - timedelta(hours=1)).isoformat()}]))
    req = PredictRequest(aoi_id="aoi_0001", observations=[
        {"modality": "MS", "captured_at": (NOW - timedelta(hours=1)).isoformat()}])
    for i in range(20):
        out = {**mock_out, "model": FUSION.model_dump(), "fallback": False, "latency_ms": float(i + 1)}
        record_prediction(con, f"pred_{i}", req, out, NOW - timedelta(minutes=i), "u_analyst")
    for i in range(2):
        record_prediction(con, f"fb_{i}", req, {**mock_out, "fallback": True, "latency_ms": 3.0},
                          NOW - timedelta(minutes=i), "u_analyst")
    con.commit()
    return con


def run(con, name, **params):
    cur = con.execute(doc_queries()[name], {"since": ts(NOW - timedelta(hours=24)), **params})
    return [tuple(r) for r in cur.fetchall()]


def test_doc_ddl_matches_schema_file():
    text = (DOCS / "ONTOLOGY_WAREHOUSE.md").read_text(encoding="utf-8")
    ddl = re.search(r"## DDL\n```sql\n(.*?)```", text, re.S).group(1)
    assert ddl == SCHEMA_FILE.read_text(encoding="utf-8")


def test_all_twelve_queries_documented_and_run(wh):
    qs = doc_queries()
    assert len(qs) == 12
    for name in qs:
        run(wh, name, aoi_id="aoi_0001", incident_id=ALGAL, user_id="u_responder")


def test_ontology_enforced_by_constraints(wh):
    bad = [
        "UPDATE incident SET severity = 5 WHERE incident_id = '" + ALGAL + "'",
        "UPDATE incident SET incident_type = 'meteor' WHERE incident_id = '" + ALGAL + "'",
        "UPDATE incident SET status = 'closed' WHERE incident_id = '" + ALGAL + "'",
        "UPDATE incident SET confidence = 1.5 WHERE incident_id = '" + ALGAL + "'",
        "INSERT INTO incident_evidence VALUES ('" + ALGAL + "', 'SAR', 0.1)",
        "UPDATE aoi SET min_lon = 10 WHERE aoi_id = 'aoi_0001'",
    ]
    for sql in bad:
        with pytest.raises(sqlite3.IntegrityError):
            wh.execute(sql)


def test_analyst_queries(wh):
    assert [r[0] for r in run(wh, "q1_active_incidents_in_aoi", aoi_id="aoi_0001")] == [ALGAL]
    assert [r[0] for r in run(wh, "q2_evidence_for_incident", incident_id=ALGAL)] == \
        ["Hyperspectral", "Multispectral", "Camera stills"]
    (q3,) = run(wh, "q3_needs_verification")
    assert q3[0] == "inc_0009" and q3[-1].startswith("model does not know")
    assert run(wh, "q4_false_alarms_by_confidence") == [("0.0-0.5", 1, 1, 1.0), ("0.5-0.7", 1, 0, 0.0)]
    hist = run(wh, "q5_status_history", incident_id=PLUME)
    assert [h[1] for h in hist] == ["open", "dismissed"] and hist[1][2] == "system"


def test_responder_and_decision_queries(wh):
    assert [r[0] for r in run(wh, "q6_my_active_incidents", user_id="u_responder")] == ["inc_0009", ALGAL]
    assert run(wh, "q6_my_active_incidents", user_id="u_analyst") == []           # no assigned AOIs
    assert {r[0]: r[2] for r in run(wh, "q7_active_by_severity")} == {4: 1, 3: 0, 2: 1, 1: 0}
    assert run(wh, "q8_new_incidents_by_type") == [("Flood", 2, 4), ("Algal bloom", 1, 2), ("Industrial plume", 1, 1)]
    assert run(wh, "q8_new_incidents_by_type", since=ts(NOW + timedelta(hours=1))) == []
    assert [r[0] for r in run(wh, "q9_reportable_incidents")] == ["inc_0009"]   # mock rows excluded


def test_admin_queries(wh):
    health = {(r[0], r[1]): r[2:] for r in run(wh, "q10_model_health")}
    assert health[("fusion", "1")] == (20, 0, 10.5)
    assert health[("sentinelfusion-mock", "0.1.0")] == (2, 2, 3.0)
    p95 = {(r[0], r[1]): (r[2], r[3]) for r in run(wh, "q11_p95_latency")}
    assert p95[("fusion", "1")] == (20, 19.0) and p95[("sentinelfusion-mock", "0.1.0")] == (2, 3.0)
    stale = run(wh, "q12_stale_sources")
    assert len(stale) == 3 * 5 - 1 and not any(r[0] == "aoi_0001" and r[2] == "MS" for r in stale)


def test_prediction_rows_complete(wh):
    assert wh.execute("SELECT COUNT(*) FROM prediction_probability WHERE prediction_id = 'pred_0'").fetchone()[0] == 7
    s = wh.execute("SELECT SUM(probability) FROM prediction_probability WHERE prediction_id = 'pred_0'").fetchone()[0]
    assert abs(s - 1) < 1e-4
    assert wh.execute("SELECT COUNT(*) FROM observation").fetchone()[0] == 1            # same obs deduplicated
    assert wh.execute("SELECT COUNT(*) FROM prediction_observation").fetchone()[0] == 22


def test_cli_exports_demo(tmp_path, capsys):
    out = tmp_path / "w.db"
    main(["--out", str(out)])
    assert "3 incidents" in capsys.readouterr().out
    con = sqlite3.connect(out)
    assert con.execute("SELECT COUNT(*) FROM user_aoi").fetchone()[0] == 2
    assert con.execute("SELECT mock, data FROM model").fetchall() == [(1, "none")]
