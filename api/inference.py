"""Inference backends behind one interface.

`MockPredictor` is deterministic and obeys docs/API_CONTRACT.md ("Mock inference rules").
`FallbackPredictor` wraps a real predictor; if it raises, the mock answers with
`fallback=True`. The trained model (T65) plugs in as another `Predictor`.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import time
from datetime import datetime, timezone
from typing import Protocol

import numpy as np

from api.schemas import INCIDENT_TYPES, ModelRef, PredictRequest
from api.store import MOCK_MODEL

log = logging.getLogger("sentinelfusion.inference")

KEYWORDS = {
    "wildfire": ("fire", "smoke", "blaze", "burn"),
    "flood": ("flood", "inundat", "overflow", "submerged"),
    "oil_spill": ("oil", "slick", "spill"),
    "algal_bloom": ("algae", "algal", "bloom", "cyanobacteria"),
    "industrial_plume": ("plume", "emission", "gas leak", "chimney"),
    "landslide": ("landslide", "mudslide", "debris flow"),
}


class Predictor(Protocol):
    info: ModelRef

    def predict(self, req: PredictRequest) -> dict: ...


def _softmax(x: np.ndarray) -> np.ndarray:
    e = np.exp(x - x.max())
    return e / e.sum()


class MockPredictor:
    info = MOCK_MODEL

    def predict(self, req: PredictRequest, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        canon = json.dumps(req.model_dump(mode="json"), sort_keys=True)
        seed = int.from_bytes(hashlib.sha256(canon.encode()).digest()[:8], "big")
        rng = np.random.default_rng(seed)

        obs = req.observations
        modalities = sorted({o.modality for o in obs})
        ages_days = np.array([max(0.0, (now - o.captured_at).total_seconds() / 86400) for o in obs])

        logits = rng.normal(0.0, 1.0, size=len(INCIDENT_TYPES))
        text = " ".join((o.text or "").lower() for o in obs if o.modality == "TXT")
        for k, words in KEYWORDS.items():
            if any(w in text for w in words):
                logits[INCIDENT_TYPES.index(k)] += 2.5
        sharpness = 0.6 + 0.4 * len(modalities)
        probs = _softmax(logits * sharpness)

        top = int(probs.argmax())
        conf = float(probs[top])
        entropy = float(-(probs * np.log(probs + 1e-12)).sum() / math.log(len(probs)))
        staleness = float(np.clip(ages_days.min() / 30.0, 0, 1))
        epistemic = float(np.clip(0.5 / math.sqrt(len(obs)) + 0.3 * staleness + 0.1 * (5 - len(modalities)) / 4, 0, 1))
        aleatoric = float(np.clip(0.6 * entropy, 0, 1))
        total = float(min(1.0, math.hypot(epistemic, aleatoric)))

        weights: dict[str, float] = {}
        for o, age in zip(obs, ages_days):
            weights[o.modality] = weights.get(o.modality, 0.0) + math.exp(-age / 7.0)
        z = sum(weights.values()) or 1.0
        evidence = {m: round(w / z, 4) for m, w in sorted(weights.items())}

        incident_type = INCIDENT_TYPES[top]
        severity = 0 if incident_type == "none" else min(4, 1 + int(conf * 4 * (1 - total / 2)))
        return {
            "incident_type": incident_type,
            "probabilities": {t: round(float(p), 6) for t, p in zip(INCIDENT_TYPES, probs)},
            "severity": severity,
            "confidence": round(conf, 4),
            "uncertainty": {"epistemic": round(epistemic, 4), "aleatoric": round(aleatoric, 4), "total": round(total, 4)},
            "evidence": evidence,
        }


class FallbackPredictor:
    def __init__(self, primary: Predictor, fallback: Predictor | None = None):
        self.primary, self.fallback = primary, fallback or MockPredictor()
        self.info = primary.info

    def predict_with_meta(self, req: PredictRequest) -> tuple[dict, ModelRef, bool]:
        try:
            return self.primary.predict(req), self.primary.info, False
        except Exception as e:  # noqa: BLE001 - any model failure falls back
            if getattr(e, "expected", False):   # e.g. inputs the model cannot use: no traceback
                log.info("model %s declined the request (%s); using fallback", self.primary.info.name, e)
            else:
                log.exception("primary model %s failed; using fallback", self.primary.info.name)
            return self.fallback.predict(req), self.fallback.info, True


def run_prediction(predictor: Predictor | FallbackPredictor, req: PredictRequest) -> dict:
    t = time.perf_counter()
    if isinstance(predictor, FallbackPredictor):
        out, model, fell_back = predictor.predict_with_meta(req)
    else:
        out, model, fell_back = predictor.predict(req), predictor.info, False
    return {
        "aoi_id": req.aoi_id,
        **out,
        "model": model.model_dump(),
        "fallback": fell_back,
        "latency_ms": round((time.perf_counter() - t) * 1000, 3),
    }
