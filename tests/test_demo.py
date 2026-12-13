"""Live demo prototype: synthetic demo model, scenarios, demo endpoints, scenario behaviour."""
import json

import pytest

torch = pytest.importorskip("torch")

from fastapi.testclient import TestClient  # noqa: E402

from ai.registry import Registry  # noqa: E402
from api import demo  # noqa: E402
from api.main import create_app  # noqa: E402
from api.real_predictor import default_predictor  # noqa: E402
from api.store import DEMO_PASSWORD, seeded_store  # noqa: E402

pytestmark = pytest.mark.torch


@pytest.fixture(scope="module")
def demo_dir(tmp_path_factory):
    return demo.prepare(tmp_path_factory.mktemp("demo"), steps=600, log=lambda *_: None)


def test_demo_events_have_stale_only_share():
    ev = demo.demo_events(400, seed=3)
    stale_first = ev["age"][:, 0] > 3.0
    assert 0.2 < stale_first.float().mean() < 0.4
    fresh_informative = (ev["modality"] <= 1) & (ev["age"] <= 3.0) & ev["mask"]
    assert not fresh_informative[stale_first].any()          # no fresh satellite evidence left


def test_prepare_registers_synthetic_candidate(demo_dir):
    (e,) = Registry(demo_dir / "registry.json").entries("fusion-demo")
    assert e["synthetic"] is True and e["stage"] == "candidate"     # never promoted
    sc = json.loads((demo_dir / "scenarios.json").read_text())
    assert [s["id"] for s in sc] == [s["id"] for s in demo.SCENARIOS]
    assert all(len(o["features"]) == demo.DIM for s in sc for o in s["observations"])


def _client(monkeypatch, demo_dir):
    for k, v in demo.demo_env(demo_dir).items():
        monkeypatch.setenv(k, v)
    app = create_app(seeded_store(), predictor=default_predictor())
    c = TestClient(app)
    tok = c.post("/api/auth/login", json={"username": "analyst", "password": DEMO_PASSWORD}).json()["token"]
    return c, {"Authorization": f"Bearer {tok}"}


def test_demo_endpoints_only_when_enabled(monkeypatch, demo_dir):
    monkeypatch.delenv("SENTINEL_DEMO_SCENARIOS", raising=False)
    c = TestClient(create_app(seeded_store()))
    assert c.get("/api/demo/scenarios").status_code == 404
    c, h = _client(monkeypatch, demo_dir)
    assert c.get("/api/demo/scenarios").status_code == 401                       # needs sign-in
    assert len(c.get("/api/demo/scenarios", headers=h).json()) == len(demo.SCENARIOS)
    models = c.get("/api/models", headers=h).json()
    assert models[0]["name"] == "fusion-demo" and models[0]["data"] == "synthetic"


def test_scenarios_behave_as_their_stories_say(monkeypatch, demo_dir):
    c, h = _client(monkeypatch, demo_dir)
    out = {}
    for s in c.get("/api/demo/scenarios", headers=h).json():
        r = c.post("/api/inference/predict", json=s["request"], headers=h)
        assert r.status_code == 200 and r.json()["fallback"] is False
        out[s["id"]] = r.json()
    for k, t in (("flood_fresh", "flood"), ("bloom_hs", "algal_bloom"), ("fire_multi", "wildfire")):
        assert out[k]["incident_type"] == t and out[k]["incident_id"], k                 # alert raised
    for k in ("stale", "noise_only"):
        assert out[k].get("incident_id") is None and out[k]["uncertainty"]["total"] >= 0.5, k
    assert out["flood_fresh"]["uncertainty"]["total"] < 0.25                            # "Confident"
    assert out["fire_multi"]["uncertainty"]["total"] >= 0.25                            # a warning, not "Confident"
    n = len(c.get("/api/incidents", headers=h).json())
    assert c.post("/api/demo/reset", headers=h).json() == {"status": "reset"}
    assert len(c.get("/api/incidents", headers=h).json()) == n - 3                      # back to seed
