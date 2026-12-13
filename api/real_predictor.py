"""Trained model behind the same Predictor interface (T65).

Loads the production entry of the model registry (`results/registry.json`, T63/T39): the
fusion checkpoint plus its `encoder` companion, both hash-verified by `Registry.resolve`.

How request observations are used (documented in docs/API_CONTRACT.md, "Real model rules"):
- `features` (length = model embedding dim): used directly as the observation embedding;
- `uri` for HS/MS: a preprocessed tile (`.npz` with key `x`, already normalised by
  pipeline.preprocess) under SENTINEL_DATA_ROOT; it is encoded with the registered encoder.
  Paths outside that folder are refused;
- anything else (TXT, RGB, VID without `features`) is ignored: those encoders are not trained.
If no observation is usable, `UnsupportedInput` is raised and FallbackPredictor answers
with the mock (`fallback: true`).

Probabilities are calibrated (temperature from the checkpoint) means over 20 MC-dropout
passes; uncertainty = (epistemic, aleatoric, total) from ai.heads.mc_predict, all 0..1.
Severity: the public training data has no severity labels, so severity is a documented rule
`0` for `none`, else `1 + floor(4 * confidence * (1 - total))` capped at 4.
"""
from __future__ import annotations

import logging
import math
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from api.schemas import INCIDENT_TYPES, MODALITIES, ModelRef, PredictRequest

log = logging.getLogger("sentinelfusion.real_predictor")

PIXEL_MODALITIES = ("HS", "MS")


class UnsupportedInput(ValueError):
    """The request has nothing this model can use; an expected case, logged without a traceback."""
    expected = True


def severity_rule(incident_type: str, confidence: float, total_uncertainty: float) -> int:
    if incident_type == "none":
        return 0
    return int(min(4, 1 + math.floor(4 * confidence * (1 - total_uncertainty))))


class RealPredictor:
    def __init__(self, registry_path: Path | str, name: str = "fusion", data_root: Path | str | None = None,
                 passes: int = 20, version: int | str = "production"):
        import torch  # heavy imports only when a real model is configured
        from ai.encoders import SpectralSpatialEncoder
        from ai.evaluate import load_checkpoint
        from ai.registry import Registry

        self.torch = torch
        reg = Registry(registry_path)
        path, entry = reg.resolve(name, version)        # verifies checkpoint + companion hashes
        self.model, ck = load_checkpoint(path)
        self.temperature = float(ck.get("temperature", 1.0))
        self.dim = int(self.model.config["dim"])
        self.encoder = None
        if "encoder" in entry.get("companions", {}):
            enc = torch.load(reg.companion_path(entry, "encoder"), map_location="cpu", weights_only=False)
            self.encoder = SpectralSpatialEncoder(**enc["encoder_config"])
            self.encoder.load_state_dict(enc["encoder"])
            self.encoder.eval()
            if self.encoder.dim != self.dim:
                raise ValueError(f"encoder dim {self.encoder.dim} != fusion dim {self.dim}")
        self.passes = passes
        self.data_root = Path(data_root or os.environ.get("SENTINEL_DATA_ROOT", "data/processed")).resolve()
        self.entry = entry
        self.info = ModelRef(name=entry["name"], version=str(entry["version"]), mock=False)
        self.lock = threading.Lock()   # MC dropout toggles module state: one request at a time
        log.info("loaded %s v%s (synthetic=%s, encoder=%s)", entry["name"], entry["version"],
                 entry["synthetic"], self.encoder is not None)

    # ------------------------------------------------------------ inputs
    def _tile(self, uri: str) -> np.ndarray:
        p = (self.data_root / uri).resolve()
        if self.data_root not in p.parents:
            raise UnsupportedInput(f"uri outside SENTINEL_DATA_ROOT: {uri}")
        if p.suffix not in (".npz", ".npy") or not p.exists():
            raise UnsupportedInput(f"tile not found or not .npz/.npy: {uri}")
        x = np.load(p)["x"] if p.suffix == ".npz" else np.load(p)
        if x.ndim != 3:
            raise UnsupportedInput(f"tile must be (C, H, W), got {x.shape}")
        return x.astype(np.float32)

    def _embed(self, o) -> "object | None":
        torch = self.torch
        if o.features is not None:
            if len(o.features) != self.dim:
                raise UnsupportedInput(f"features must have length {self.dim}, got {len(o.features)}")
            return torch.tensor(o.features, dtype=torch.float32)
        if o.uri and o.modality in PIXEL_MODALITIES and self.encoder is not None:
            with torch.no_grad():
                return self.encoder(torch.from_numpy(self._tile(o.uri))[None])[0]
        return None

    # ------------------------------------------------------------ predict
    def predict(self, req: PredictRequest, now: datetime | None = None) -> dict:
        from ai.fusion import modality_weights
        from ai.heads import mc_predict

        torch = self.torch
        now = now or datetime.now(timezone.utc)
        embs, mods, ages = [], [], []
        for o in req.observations:
            e = self._embed(o)
            if e is None:
                continue
            embs.append(e)
            mods.append(MODALITIES.index(o.modality))
            ages.append(max(0.0, (now - o.captured_at).total_seconds() / 86400))
        if not embs:
            raise UnsupportedInput("no observation the model can use (needs `features` or an HS/MS tile `uri`)")
        batch = {"emb": torch.stack(embs)[None], "modality": torch.tensor([mods]),
                 "age": torch.tensor([ages], dtype=torch.float32),
                 "mask": torch.ones(1, len(embs), dtype=torch.bool)}
        with self.lock, torch.no_grad():
            pred = mc_predict(lambda: self.model(batch), self.passes, self.temperature, model=self.model)
            self.model.eval()
            attn = self.model(batch)["attn"]
        probs = pred.probs[0].double()
        probs = probs / probs.sum()
        top = int(probs.argmax())
        incident = INCIDENT_TYPES[top]
        conf = float(probs[top])
        unc = {"epistemic": float(pred.epistemic[0]), "aleatoric": float(pred.aleatoric[0]),
               "total": float(pred.total[0])}
        unc = {k: round(min(1.0, max(0.0, v)), 4) for k, v in unc.items()}
        (weights,) = modality_weights(attn, batch["modality"], batch["mask"])
        return {
            "incident_type": incident,
            "probabilities": {t: round(float(p), 6) for t, p in zip(INCIDENT_TYPES, probs)},
            "severity": severity_rule(incident, conf, unc["total"]),
            "confidence": round(conf, 4),
            "uncertainty": unc,
            "evidence": {m: round(w, 4) for m, w in sorted(weights.items())},
        }


def default_predictor():
    """Predictor for the served app: the registry's production model wrapped in
    FallbackPredictor, or the mock when no registry/model is available.

    SENTINEL_MODEL=mock forces the mock; SENTINEL_REGISTRY (default results/registry.json),
    SENTINEL_MODEL_NAME (default fusion) and SENTINEL_MODEL_VERSION (default production;
    a number selects that version, e.g. the synthetic demo model) choose the model."""
    from api.inference import FallbackPredictor, MockPredictor
    if os.environ.get("SENTINEL_MODEL", "auto") == "mock":
        return MockPredictor()
    reg = Path(os.environ.get("SENTINEL_REGISTRY", "results/registry.json"))
    if not reg.exists():
        log.info("no model registry at %s: serving the mock", reg)
        return MockPredictor()
    try:
        version = os.environ.get("SENTINEL_MODEL_VERSION", "production")   # a number pins one version
        version = int(version) if version.isdigit() else version
        return FallbackPredictor(RealPredictor(reg, os.environ.get("SENTINEL_MODEL_NAME", "fusion"), version=version))
    except Exception as e:  # noqa: BLE001 - never fail startup because of the model
        log.warning("could not load the production model (%s): serving the mock", e)
        return MockPredictor()
