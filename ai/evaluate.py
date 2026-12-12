"""Evaluation (T62, spec section 5.4): macro-F1, ROC-AUC (one-vs-rest), ECE (15 bins),
NLL, Brier, severity MAE, uncertainty summaries, p50/p95 latency, and ablations
(each modality removed; temporal decay off).

    python -m ai.evaluate --checkpoint ckpt.pt --data test.pt [--val val.pt] --out results/<job>_metrics.json
    python -m ai.evaluate --smoke --out results/evaluate_smoke_metrics.json     # CPU, synthetic

Checkpoint: torch.save({"model": state_dict, "config": FusionClassifier.config,
"temperature": float (optional), "data": {...provenance...}}). If --val is given, the
temperature is (re)fitted on it; the test set is never used for fitting.
"""
from __future__ import annotations

import argparse
import json
import platform
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

from ai import INCIDENT_TYPES, MODALITIES
from ai.heads import ece, fit_temperature, mc_predict
from ai.model import FusionClassifier, load_batch, subset, to_device


# ---------------------------------------------------------------- metrics

def confusion(pred: np.ndarray, y: np.ndarray, c: int) -> np.ndarray:
    m = np.zeros((c, c), dtype=np.int64)
    np.add.at(m, (y, pred), 1)
    return m


def f1_scores(pred, y, c) -> tuple[float, list[float | None]]:
    """Macro-F1 over classes present in y or pred (absent classes are None, not 0)."""
    m = confusion(pred, y, c)
    per = []
    for k in range(c):
        tp, fp, fn = m[k, k], m[:, k].sum() - m[k, k], m[k, :].sum() - m[k, k]
        per.append(None if tp + fp + fn == 0 else float(2 * tp / (2 * tp + fp + fn)))
    vals = [v for v in per if v is not None]
    return (float(np.mean(vals)) if vals else 0.0), per


def _avg_ranks(x: np.ndarray) -> np.ndarray:
    order = np.argsort(x, kind="mergesort")
    ranks = np.empty(len(x))
    xs = x[order]
    i = 0
    while i < len(x):
        j = i
        while j + 1 < len(x) and xs[j + 1] == xs[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def binary_auc(score: np.ndarray, pos: np.ndarray) -> float | None:
    n1, n0 = int(pos.sum()), int((~pos).sum())
    if n1 == 0 or n0 == 0:
        return None
    r = _avg_ranks(score)
    return float((r[pos].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def roc_auc_ovr(probs: np.ndarray, y: np.ndarray) -> tuple[float | None, list[float | None]]:
    per = [binary_auc(probs[:, k], y == k) for k in range(probs.shape[1])]
    vals = [v for v in per if v is not None]
    return (float(np.mean(vals)) if vals else None), per


def classification_metrics(probs: torch.Tensor, y: torch.Tensor, names=INCIDENT_TYPES) -> dict:
    p, t = probs.numpy(), y.numpy()
    pred = p.argmax(1)
    c = p.shape[1]
    f1, f1_per = f1_scores(pred, t, c)
    auc, auc_per = roc_auc_ovr(p, t)
    onehot = np.eye(c)[t]
    return {
        "n": int(len(t)),
        "accuracy": float((pred == t).mean()),
        "macro_f1": f1,
        "roc_auc_ovr": auc,
        "ece_15": ece(probs, y, 15),
        "nll": float(-np.log(np.clip(p[np.arange(len(t)), t], 1e-12, None)).mean()),
        "brier": float(((p - onehot) ** 2).sum(1).mean()),
        "per_class": {names[k]: {"f1": f1_per[k], "roc_auc": auc_per[k], "support": int((t == k).sum())}
                      for k in range(c)},
        "confusion": confusion(pred, t, c).tolist(),
    }


# ---------------------------------------------------------------- prediction / latency

def predict(model: FusionClassifier, batch: dict, temperature: float, passes: int, batch_size: int = 256):
    preds = []
    for s in range(0, len(batch["type"]), batch_size):
        b = subset(batch, slice(s, s + batch_size))
        preds.append(mc_predict(lambda: model(b), passes, temperature, model=model))
    cat = lambda f: torch.cat([getattr(p, f) for p in preds])  # noqa: E731
    return {f: cat(f) for f in ("probs", "severity", "epistemic", "aleatoric", "total")}


@torch.no_grad()
def eval_logits(model, batch, batch_size=256) -> torch.Tensor:
    model.eval()
    return torch.cat([model(subset(batch, slice(s, s + batch_size)))["type_logits"]
                      for s in range(0, len(batch["type"]), batch_size)])


def latency(model, batch, passes: int, runs: int = 50, warmup: int = 5, device: str = "cpu") -> dict:
    """Single-event latency of the served path (MC dropout with `passes` passes)."""
    one = to_device(subset(batch, slice(0, 1)), device)
    model.to(device)
    times = []
    for i in range(warmup + runs):
        if device.startswith("cuda"):
            torch.cuda.synchronize()
        t0 = time.perf_counter()
        mc_predict(lambda: model(one), passes, 1.0, model=model)
        if device.startswith("cuda"):
            torch.cuda.synchronize()
        if i >= warmup:
            times.append((time.perf_counter() - t0) * 1000)
    model.to("cpu")
    return {"device": device, "mc_passes": passes, "runs": runs,
            "p50_ms": float(np.percentile(times, 50)), "p95_ms": float(np.percentile(times, 95))}


# ---------------------------------------------------------------- full evaluation

def drop_modality(batch: dict, m: int) -> dict:
    b = dict(batch)
    b["mask"] = batch["mask"] & (batch["modality"] != m)
    return b


def baselines(prior: torch.Tensor, n: int, target: torch.Tensor) -> dict:
    """Data-only baselines (EXPERIMENTS.md H2). `prior`: class frequencies from a split other
    than test (val), so no test label leaks into the baseline."""
    prior = prior.float() / prior.sum()
    majority = F.one_hot(prior.argmax(), len(prior)).float().expand(n, -1)
    keys = ("macro_f1", "accuracy", "roc_auc_ovr", "ece_15", "nll")
    out = {}
    for name, p in (("majority", majority), ("class_prior", prior.expand(n, -1))):
        cm = classification_metrics(p.contiguous(), target)
        out[name] = {k: cm[k] for k in keys}
    return out


def evaluate(model: FusionClassifier, test: dict, temperature: float = 1.0, passes: int = 20,
             ablations: bool = True, latency_runs: int = 50, devices: tuple[str, ...] = ("cpu",),
             prior: torch.Tensor | None = None) -> dict:
    out = predict(model, test, temperature, passes)
    m = classification_metrics(out["probs"], test["type"])
    if prior is not None:
        m["baselines"] = baselines(prior, len(test["type"]), test["type"])
    sev_t = test["severity"]
    known = sev_t >= 0
    m["severity_mae"] = float((out["severity"][known] - sev_t[known].float()).abs().mean()) if known.any() else None
    if temperature != 1.0:      # before temperature scaling, to show what calibration bought (EXPERIMENTS.md H3)
        raw = classification_metrics(predict(model, test, 1.0, passes)["probs"], test["type"])
        m["uncalibrated"] = {k: raw[k] for k in ("ece_15", "nll", "brier", "macro_f1")}
    correct = out["probs"].argmax(1) == test["type"]
    m["uncertainty"] = {k: {"mean": float(out[k].mean()),
                            "mean_correct": float(out[k][correct].mean()) if correct.any() else None,
                            "mean_wrong": float(out[k][~correct].mean()) if (~correct).any() else None,
                            # does uncertainty flag errors? AUROC of uncertainty vs error
                            "error_auroc": binary_auc(out[k].numpy(), (~correct).numpy())}
                        for k in ("epistemic", "aleatoric", "total")}
    res = {"metrics": m, "temperature": temperature, "mc_passes": passes,
           "latency": [latency(model, test, passes, latency_runs, device=d) for d in devices if latency_runs]}
    if ablations:
        abl = {}
        present = sorted(set(test["modality"][test["mask"]].tolist()))
        for mi in present:
            o = predict(model, drop_modality(test, mi), temperature, passes)
            cm = classification_metrics(o["probs"], test["type"])
            abl[f"without_{MODALITIES[mi]}"] = {k: cm[k] for k in ("macro_f1", "accuracy", "ece_15", "roc_auc_ovr")}
        if model.fusion.decay:
            model.fusion.decay = False
            try:
                o = predict(model, test, temperature, passes)
            finally:
                model.fusion.decay = True
            cm = classification_metrics(o["probs"], test["type"])
            abl["decay_off"] = {k: cm[k] for k in ("macro_f1", "accuracy", "ece_15", "roc_auc_ovr")}
        for v in abl.values():
            v["delta_macro_f1"] = v["macro_f1"] - m["macro_f1"]
        res["ablations"] = abl
    return res


def git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return "unknown"


def load_checkpoint(path) -> tuple[FusionClassifier, dict]:
    ck = torch.load(path, map_location="cpu", weights_only=False)
    model = FusionClassifier(**ck["config"])
    model.load_state_dict(ck["model"])
    return model.eval(), ck


# ---------------------------------------------------------------- smoke

def smoke_model(seed: int = 0, steps: int = 150) -> tuple[FusionClassifier, dict, dict]:
    """Tiny model trained on synthetic events in seconds (CPU). Returns (model, val, test)."""
    from ai.heads import heads_loss
    from ai.synthetic import make_events
    torch.manual_seed(seed)
    tr, va, te = (make_events(n, dim=32, seed=seed + i) for i, n in enumerate((768, 256, 256)))
    model = FusionClassifier(dim=32, depth=2, heads=4, dropout=0.1)
    opt = torch.optim.AdamW(model.parameters(), lr=3e-3)
    model.train()
    for step in range(steps):
        idx = torch.randint(0, len(tr["type"]), (64,))
        b = subset(tr, idx)
        loss, _ = heads_loss(model(b), b["type"], b["severity"], samples=4)
        opt.zero_grad()
        loss.backward()
        opt.step()
    return model.eval(), va, te


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ai.evaluate")
    ap.add_argument("--checkpoint")
    ap.add_argument("--data", help="test batch (.pt from ai.model.save_batch)")
    ap.add_argument("--val", help="validation batch for temperature fitting")
    ap.add_argument("--smoke", action="store_true", help="synthetic CPU smoke run")
    ap.add_argument("--out", required=True)
    ap.add_argument("--passes", type=int, default=20)
    ap.add_argument("--latency-runs", type=int, default=50)
    ap.add_argument("--no-ablations", action="store_true")
    a = ap.parse_args(argv)

    if a.smoke:
        model, val, test = smoke_model()
        ck = {"data": {"datasets": ["synthetic"], "synthetic": True}}
    else:
        if not (a.checkpoint and a.data):
            ap.error("--checkpoint and --data are required unless --smoke")
        model, ck = load_checkpoint(a.checkpoint)
        test = load_batch(a.data)
        val = load_batch(a.val) if a.val else None
    temperature = ck.get("temperature", 1.0)
    if val is not None:
        temperature = fit_temperature(eval_logits(model, val), val["type"])
    devices = ("cpu", "cuda") if torch.cuda.is_available() else ("cpu",)
    prior = torch.bincount(val["type"], minlength=model.config["num_types"]) if val is not None else None
    res = evaluate(model, test, temperature, a.passes, not a.no_ablations, a.latency_runs, devices, prior)
    data = ck.get("data", {})
    res.update({
        "job": Path(a.out).stem.removesuffix("_metrics"),
        "synthetic": bool(data.get("synthetic", False)) or a.smoke,
        "data": data, "model_config": model.config, "checkpoint": a.checkpoint,
        "git_commit": git_commit(), "torch": torch.__version__, "python": platform.python_version(),
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=2), encoding="utf-8")
    m = res["metrics"]
    print(json.dumps({"macro_f1": m["macro_f1"], "roc_auc_ovr": m["roc_auc_ovr"], "ece_15": m["ece_15"],
                      "latency": res["latency"], "synthetic": res["synthetic"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
