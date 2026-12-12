from datetime import datetime, timedelta, timezone

from api.inference import FallbackPredictor, MockPredictor
from api.main import create_app
from api.schemas import PredictRequest
from api.store import seeded_store
from fastapi.testclient import TestClient

NOW = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)


def _req(obs):
    return PredictRequest(aoi_id="aoi_0001", observations=obs)


def _obs(mod, hours_ago=1, text=None):
    return {"modality": mod, "captured_at": (NOW - timedelta(hours=hours_ago)).isoformat(), "text": text}


def test_mock_is_deterministic_and_valid():
    m = MockPredictor()
    req = _req([_obs("MS"), _obs("TXT", text="river flood reported")])
    a, b = m.predict(req, now=NOW), m.predict(req, now=NOW)
    assert a == b
    assert abs(sum(a["probabilities"].values()) - 1) < 1e-4
    assert abs(sum(a["evidence"].values()) - 1) < 1e-3
    assert 0 <= a["uncertainty"]["total"] <= 1
    assert a["incident_type"] == "flood"  # keyword nudge


def test_more_and_fresher_evidence_lowers_epistemic():
    m = MockPredictor()
    few_old = m.predict(_req([_obs("MS", hours_ago=24 * 20)]), now=NOW)
    many_fresh = m.predict(
        _req([_obs(x) for x in ("HS", "MS", "RGB", "VID", "TXT")] * 3), now=NOW
    )
    assert many_fresh["uncertainty"]["epistemic"] < few_old["uncertainty"]["epistemic"]


def test_predict_route_records_incident(client, auth):
    a = auth("analyst")
    body = {"aoi_id": "aoi_0001", "observations": [_obs("TXT", text="huge oil slick spotted"), _obs("MS"), _obs("HS")]}
    r = client.post("/api/inference/predict", headers=a, json=body)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["model"]["mock"] is True and p["fallback"] is False
    if p["incident_type"] != "none" and p["confidence"] >= 0.5:
        inc = client.get(f"/api/incidents/{p['incident_id']}", headers=a).json()
        assert "MOCK" in inc["summary"]


def test_predict_rbac_and_validation(client, auth):
    body = {"aoi_id": "aoi_0001", "observations": [_obs("MS")]}
    assert client.post("/api/inference/predict", headers=auth("responder"), json=body).status_code == 403
    assert client.post("/api/inference/predict", headers=auth("analyst"), json={"aoi_id": "aoi_0001", "observations": []}).status_code == 422
    assert client.post("/api/inference/predict", headers=auth("analyst"), json={**body, "aoi_id": "zzz"}).status_code == 404


class _Broken:
    info = MockPredictor.info.model_copy(update={"name": "broken", "mock": False})

    def predict(self, req):
        raise RuntimeError("boom")


def test_fallback_when_model_fails(auth):
    c = TestClient(create_app(seeded_store(), FallbackPredictor(_Broken())))
    from api.store import DEMO_PASSWORD

    tok = c.post("/api/auth/login", json={"username": "analyst", "password": DEMO_PASSWORD}).json()["token"]
    r = c.post(
        "/api/inference/predict",
        headers={"Authorization": f"Bearer {tok}"},
        json={"aoi_id": "aoi_0001", "observations": [_obs("MS")]},
    )
    assert r.status_code == 200
    assert r.json()["fallback"] is True and r.json()["model"]["mock"] is True
