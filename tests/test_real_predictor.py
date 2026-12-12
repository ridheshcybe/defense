"""T65 tests: registry model behind /api/inference/predict with the same contract."""
import json
import threading
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from fastapi.testclient import TestClient  # noqa: E402

from ai.encoders import SpectralSpatialEncoder  # noqa: E402
from ai.model import FusionClassifier  # noqa: E402
from ai.registry import Registry, RegistryError  # noqa: E402
from api.inference import FallbackPredictor, MockPredictor  # noqa: E402
from api.main import create_app  # noqa: E402
from api.real_predictor import RealPredictor, UnsupportedInput, default_predictor, severity_rule  # noqa: E402
from api.schemas import Prediction, PredictRequest  # noqa: E402
from api.store import DEMO_PASSWORD, seeded_store  # noqa: E402

pytestmark = pytest.mark.torch
NOW = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
DIM = 16


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    """Small real fusion model + encoder, registered and promoted (marked non-synthetic)."""
    base = tmp_path_factory.mktemp("t65")
    torch.manual_seed(0)
    fusion = FusionClassifier(dim=DIM, depth=1, heads=2, dropout=0.1)
    enc_cfg = dict(dim=DIM, patch=4, depth=1, heads=2, spectral_channels=2, spectral_bins=4)
    enc = SpectralSpatialEncoder(**enc_cfg)
    (base / "checkpoints").mkdir()
    torch.save({"model": fusion.state_dict(), "config": fusion.config, "temperature": 1.2,
                "data": {"datasets": ["toy"], "synthetic": False}}, base / "checkpoints/fusion_final.pt")
    torch.save({"encoder": enc.state_dict(), "encoder_config": enc_cfg}, base / "checkpoints/encoder_final.pt")
    (base / "results").mkdir()
    (base / "results/fusion_eval_metrics.json").write_text(json.dumps(
        {"metrics": {"macro_f1": 0.5}, "synthetic": False, "model_config": fusion.config}), encoding="utf-8")
    Registry(base / "results/registry.json").register(
        "fusion", base / "checkpoints/fusion_final.pt", base / "results/fusion_eval_metrics.json",
        promote=True, companions={"encoder": base / "checkpoints/encoder_final.pt"})
    tiles = base / "processed/ds/tiles"
    tiles.mkdir(parents=True)
    np.savez(tiles / "t1.npz", x=np.random.default_rng(0).normal(size=(13, 16, 16)).astype(np.float16))
    (base / "secret.npz").write_bytes(b"x")
    pred = RealPredictor(base / "results/registry.json", data_root=base / "processed", passes=5)
    return base, pred


def req(*obs):
    return PredictRequest(aoi_id="aoi_0001", observations=list(obs))


def feat(mod="MS", hours=1, seed=0):
    v = np.random.default_rng(seed).normal(size=DIM).tolist()
    return {"modality": mod, "captured_at": (NOW - timedelta(hours=hours)).isoformat(), "features": v}


def test_contract_shape_with_features(setup):
    _, p = setup
    out = p.predict(req(feat("MS"), feat("HS", hours=48, seed=1)), now=NOW)
    Prediction(aoi_id="aoi_0001", model=p.info.model_dump(), latency_ms=1.0, **out)   # schema-valid
    assert abs(sum(out["probabilities"].values()) - 1) < 1e-4
    assert set(out["evidence"]) == {"MS", "HS"} and abs(sum(out["evidence"].values()) - 1) < 1e-3
    assert all(0 <= v <= 1 for v in out["uncertainty"].values())
    assert out["confidence"] == pytest.approx(max(out["probabilities"].values()), abs=1e-4)
    assert p.info.mock is False and p.info.version == "1"


def test_tile_uri_is_encoded_and_text_ignored(setup):
    _, p = setup
    tile = {"modality": "HS", "captured_at": NOW.isoformat(), "uri": "ds/tiles/t1.npz"}
    text = {"modality": "TXT", "captured_at": NOW.isoformat(), "text": "smoke over the ridge"}
    out = p.predict(req(tile, text), now=NOW)
    assert set(out["evidence"]) == {"HS"}                       # TXT encoder untrained -> ignored


@pytest.mark.parametrize("bad", ["../secret.npz", "ds/tiles/missing.npz", "/etc/passwd"])
def test_unsafe_or_missing_uri_refused(setup, bad):
    _, p = setup
    with pytest.raises(UnsupportedInput):
        p.predict(req({"modality": "MS", "captured_at": NOW.isoformat(), "uri": bad}), now=NOW)


def test_unusable_inputs_fall_back_to_mock(setup):
    _, p = setup
    with pytest.raises(UnsupportedInput):
        p.predict(req({"modality": "TXT", "captured_at": NOW.isoformat(), "text": "flood"}), now=NOW)
    with pytest.raises(UnsupportedInput, match="length"):
        p.predict(req({"modality": "MS", "captured_at": NOW.isoformat(), "features": [0.0, 1.0]}), now=NOW)
    out, model, fell_back = FallbackPredictor(p).predict_with_meta(
        req({"modality": "TXT", "captured_at": NOW.isoformat(), "text": "flood"}))
    assert fell_back and model.mock


def test_severity_rule():
    assert severity_rule("none", 0.99, 0.0) == 0
    assert severity_rule("flood", 0.2, 0.9) == 1
    assert severity_rule("flood", 1.0, 0.0) == 4
    assert severity_rule("wildfire", 0.6, 0.25) == 2


def test_concurrent_requests(setup):
    _, p = setup
    errors = []

    def go(i):
        try:
            p.predict(req(feat(seed=i)), now=NOW)
        except Exception as e:  # pragma: no cover
            errors.append(e)
    threads = [threading.Thread(target=go, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and not p.model.training


def test_api_end_to_end(setup):
    _, p = setup
    client = TestClient(create_app(seeded_store(), predictor=FallbackPredictor(p)))
    tok = client.post("/api/auth/login", json={"username": "analyst", "password": DEMO_PASSWORD}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    body = {"aoi_id": "aoi_0001", "observations": [feat("MS"), feat("HS", seed=2)]}
    r = client.post("/api/inference/predict", json=body, headers=h)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["model"] == {"name": "fusion", "version": "1", "mock": False} and j["fallback"] is False
    text_only = {"aoi_id": "aoi_0001", "observations": [{"modality": "TXT", "captured_at": NOW.isoformat(),
                                                          "text": "oil slick"}]}
    j2 = client.post("/api/inference/predict", json=text_only, headers=h).json()
    assert j2["fallback"] is True and j2["model"]["mock"] is True
    models = client.get("/api/models", headers=h).json()
    assert models[0]["name"] == "fusion" and models[0]["data"] == "real" and models[0]["mock"] is False
    assert client.get("/api/health").json()["model"]["mock"] is False


def test_default_predictor_selection(setup, tmp_path, monkeypatch):
    base, _ = setup
    monkeypatch.setenv("SENTINEL_REGISTRY", str(base / "results/registry.json"))
    monkeypatch.setenv("SENTINEL_DATA_ROOT", str(base / "processed"))
    assert isinstance(default_predictor(), FallbackPredictor)
    monkeypatch.setenv("SENTINEL_MODEL", "mock")
    assert isinstance(default_predictor(), MockPredictor)
    monkeypatch.delenv("SENTINEL_MODEL")
    monkeypatch.setenv("SENTINEL_REGISTRY", str(tmp_path / "none.json"))
    assert isinstance(default_predictor(), MockPredictor)
    monkeypatch.setenv("SENTINEL_MODEL_NAME", "unknown")
    monkeypatch.setenv("SENTINEL_REGISTRY", str(base / "results/registry.json"))
    assert isinstance(default_predictor(), MockPredictor)        # load failure -> mock, no crash


def test_tampered_checkpoint_not_served(setup, tmp_path):
    import shutil
    base, _ = setup
    copy = tmp_path / "b"
    shutil.copytree(base, copy)
    (copy / "checkpoints/encoder_final.pt").write_bytes(b"tampered")
    with pytest.raises(RegistryError):
        RealPredictor(copy / "results/registry.json")


def test_declined_input_logs_without_traceback(setup, caplog):
    import logging
    _, p = setup
    with caplog.at_level(logging.INFO, logger="sentinelfusion.inference"):
        FallbackPredictor(p).predict_with_meta(req({"modality": "TXT", "captured_at": NOW.isoformat(), "text": "x"}))
    rec = [r for r in caplog.records if r.name == "sentinelfusion.inference"]
    assert len(rec) == 1 and rec[0].levelno == logging.INFO and rec[0].exc_info is None
