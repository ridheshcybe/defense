"""T67: latency of live inference through POST /api/inference/predict.

Runs the real FastAPI app in-process (TestClient: routing, auth, validation, predictor,
incident recording, response model; no network) and times each request from the client,
next to the server-side `latency_ms` (predictor only).

Without --registry it builds a throwaway registry holding a model with the production
architecture (configs/train_fusion.yaml + configs/train_encoder.yaml) and random weights.
Latency does not depend on the weights, so this measures the served cost before training
finishes; the output says `weights: "untrained"` so it is never mistaken for an accuracy result.

    python -m api.bench --out results/latency_api.json
    python -m api.bench --registry results/registry.json --data-root data/processed
    python -m api.bench --smoke --out results/latency_api_smoke.json
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import yaml

# Targets from docs/SENTINELFUSION_SPEC.md (Non-functional): p95 on CPU.
TARGET_P95_MS = {"mock": 500.0, "real": 1500.0}
NOW = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
# Production tile shapes (configs/preprocess): MS Sentinel-2 + aerosol, HS Indian Pines.
MS_TILE = (13, 128, 128)
HS_TILE = (200, 16, 16)


def _yaml(path: str) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def build_registry(base: Path, smoke: bool = False) -> Path:
    """Promoted `fusion` entry with production architecture and random weights, plus tiles."""
    import torch
    from ai.encoders import SpectralSpatialEncoder
    from ai.model import FusionClassifier
    from ai.registry import Registry

    if smoke:
        fcfg = dict(dim=32, depth=1, heads=2, dropout=0.1, decay=True)
        ecfg = dict(dim=32, patch=8, depth=1, heads=2, dropout=0.1, spectral_channels=2, spectral_bins=4)
    else:
        m = _yaml("configs/train_fusion.yaml")["model"]
        ecfg = dict(_yaml("configs/train_encoder.yaml")["encoder"])
        fcfg = dict(dim=ecfg["dim"], depth=m["depth"], heads=m["heads"], dropout=m["dropout"], decay=m["decay"])
    torch.manual_seed(0)
    fusion, enc = FusionClassifier(**fcfg), SpectralSpatialEncoder(**ecfg)
    (base / "ck").mkdir(parents=True, exist_ok=True)
    torch.save({"model": fusion.state_dict(), "config": fusion.config, "temperature": 1.0},
               base / "ck/fusion_final.pt")
    torch.save({"encoder": enc.state_dict(), "encoder_config": ecfg}, base / "ck/encoder_final.pt")
    (base / "metrics.json").write_text(json.dumps({"metrics": {}, "synthetic": False,
                                                   "note": "latency benchmark, untrained"}))
    Registry(base / "registry.json").register(
        "fusion", base / "ck/fusion_final.pt", base / "metrics.json", promote=True,
        companions={"encoder": base / "ck/encoder_final.pt"})
    rng = np.random.default_rng(0)
    tiles = base / "processed/bench"
    tiles.mkdir(parents=True, exist_ok=True)
    for i in range(4):
        np.savez(tiles / f"ms{i}.npz", x=rng.normal(size=MS_TILE).astype(np.float16))
        np.savez(tiles / f"hs{i}.npz", x=rng.normal(size=HS_TILE).astype(np.float16))
    return base / "registry.json"


def scenarios(dim: int) -> dict[str, callable]:
    """name -> f(i) building observations for request i (distinct per i: no cache hits)."""
    def at(i: int, k: int = 0) -> str:
        return (NOW - timedelta(hours=1 + k, seconds=i)).isoformat()

    def feats(i: int, n: int) -> list[dict]:
        rng = np.random.default_rng(i)
        mods = ["HS", "MS", "RGB", "VID", "TXT"]
        return [{"modality": mods[k % 5], "captured_at": at(i, k),
                 "features": rng.normal(size=dim).round(4).tolist()} for k in range(n)]

    def tile(i: int, kind: str, k: int) -> dict:
        return {"modality": kind.upper(), "captured_at": at(i, k), "uri": f"bench/{kind}{k % 4}.npz"}

    return {
        "mock_3obs": lambda i: [{"modality": m, "captured_at": at(i, k), "text": "smoke" if m == "TXT" else None}
                                for k, m in enumerate(["MS", "HS", "TXT"])],
        "real_features_8": lambda i: feats(i, 8),
        "real_ms_tile_1": lambda i: [tile(i, "ms", 0)],
        "real_hs_tile_1": lambda i: [tile(i, "hs", 0)],
        "real_tiles_8": lambda i: [tile(i, "ms", k) for k in range(4)] + [tile(i, "hs", k) for k in range(4)],
        "fallback_text": lambda i: [{"modality": "TXT", "captured_at": at(i), "text": "oil slick"}],
    }


def _stats(xs: list[float]) -> dict:
    a = np.array(xs)
    return {"n": len(xs), "p50": round(float(np.percentile(a, 50)), 2), "p95": round(float(np.percentile(a, 95)), 2),
            "mean": round(float(a.mean()), 2), "max": round(float(a.max()), 2)}


def run(registry: Path, data_root: Path, requests: int, warmup: int, passes: int) -> dict:
    import torch
    from fastapi.testclient import TestClient

    from api.inference import FallbackPredictor, MockPredictor
    from api.main import create_app
    from api.real_predictor import RealPredictor
    from api.store import DEMO_PASSWORD, seeded_store

    real = RealPredictor(registry, data_root=data_root, passes=passes)
    apps = {"mock": create_app(seeded_store(), predictor=MockPredictor()),
            "real": create_app(seeded_store(), predictor=FallbackPredictor(real))}
    out = {}
    for name, make in scenarios(real.dim).items():
        kind = "mock" if name.startswith("mock") else "real"
        client = TestClient(apps[kind])
        tok = client.post("/api/auth/login", json={"username": "analyst", "password": DEMO_PASSWORD}).json()["token"]
        h = {"Authorization": f"Bearer {tok}"}
        wall, server, fell_back = [], [], 0
        for i in range(warmup + requests):
            body = {"aoi_id": "aoi_0001", "observations": make(i)}
            t = time.perf_counter()
            r = client.post("/api/inference/predict", json=body, headers=h)
            ms = (time.perf_counter() - t) * 1000
            if r.status_code != 200:
                raise RuntimeError(f"{name}: HTTP {r.status_code} {r.text[:200]}")
            j = r.json()
            if i >= warmup:
                wall.append(ms)
                server.append(j["latency_ms"])
                fell_back += j["fallback"]
        target = TARGET_P95_MS["mock" if kind == "mock" or name == "fallback_text" else "real"]
        s = _stats(wall)
        out[name] = {"request_ms": s, "predictor_ms": _stats(server), "fallback_rate": fell_back / requests,
                     "target_p95_ms": target, "meets_target": s["p95"] < target}
    return {"scenarios": out, "model": {**real.info.model_dump(), "config": real.model.config,
                                        "encoder": real.encoder is not None, "mc_passes": passes}}


def main(argv: list[str] | None = None) -> dict:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--registry", help="use this registry's production model (default: build an untrained one)")
    ap.add_argument("--data-root", help="tile folder for --registry (SENTINEL_DATA_ROOT)")
    ap.add_argument("--requests", type=int, default=50)
    ap.add_argument("--warmup", type=int, default=3)
    ap.add_argument("--passes", type=int, default=20)
    ap.add_argument("--threads", type=int, default=0, help="torch CPU threads (0 = torch default)")
    ap.add_argument("--smoke", action="store_true", help="tiny model, few requests (CI)")
    ap.add_argument("--out", default="results/latency_api.json")
    a = ap.parse_args(argv)
    import logging
    logging.getLogger("httpx").setLevel(logging.WARNING)   # one line per request otherwise
    import torch
    if a.threads:
        torch.set_num_threads(a.threads)
    if a.smoke:
        a.requests, a.warmup = min(a.requests, 5), 1
    with tempfile.TemporaryDirectory() as tmp:
        if a.registry:
            reg, root, weights = Path(a.registry), Path(a.data_root or os.environ.get("SENTINEL_DATA_ROOT", "data/processed")), "registry"
        else:
            reg, root, weights = build_registry(Path(tmp), smoke=a.smoke), Path(tmp) / "processed", "untrained"
        t0 = time.perf_counter()
        res = run(reg, root, a.requests, a.warmup, a.passes)
    res = {
        "job": "latency_api", "smoke": a.smoke, "weights": weights,
        "note": ("Latency only. Weights are random; accuracy is not measured here."
                 if weights == "untrained" else "Registry production model."),
        "tiles": {"MS": list(MS_TILE), "HS": list(HS_TILE)},
        **res,
        "all_meet_target": all(s["meets_target"] for s in res["scenarios"].values()),
        "machine": {"platform": platform.platform(), "processor": platform.processor(),
                    "cpu_count": os.cpu_count(), "torch": torch.__version__,
                    "torch_threads": torch.get_num_threads(), "device": "cpu"},
        "seconds": round(time.perf_counter() - t0, 1),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=2), encoding="utf-8")
    for name, s in res["scenarios"].items():
        print(f"{name:18s} p50 {s['request_ms']['p50']:8.1f} ms  p95 {s['request_ms']['p95']:8.1f} ms  "
              f"target {s['target_p95_ms']:.0f}  {'OK' if s['meets_target'] else 'MISS'}")
    return res


if __name__ == "__main__":
    main()
