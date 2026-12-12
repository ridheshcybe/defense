"""Colab job T38: fusion transformer + incident heads on T37 embeddings.

    python -m ai.train_fusion --config configs/train_fusion.yaml --resume
    python -m ai.train_fusion --config configs/train_fusion_smoke.yaml --resume   # CPU smoke

1. Builds events from `<embeddings_dir>/<ds>_<split>.pt` (ai.events) once and caches them in
   `<events_dir>/{train,val,test}.pt` (+ events_meta.json).
2. Trains ai.model.FusionClassifier with the heteroscedastic type loss + CORAL severity loss
   (unknown severity ignored). Batches are a pure function of (seed, step), optionally
   class-balanced; checkpoints every `ckpt_every` steps hold model/opt/sched/step/RNG
   (helpers shared with ai.train), so resume is exact and sessions stop after `max_hours`.
3. At the end: fits the temperature on val, writes `fusion_final.pt` in the format
   `ai.evaluate.load_checkpoint` reads (model, config, temperature, data provenance), and
   the metrics JSON with quick val/test metrics. Full evaluation + registry = T39.
"""
from __future__ import annotations

import argparse
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import torch
import yaml
from torch import nn

from ai import INCIDENT_TYPES
from ai.evaluate import classification_metrics, eval_logits
from ai.events import build_events, load_split
from ai.heads import fit_temperature, heads_loss
from ai.model import FusionClassifier, load_batch, save_batch, subset
from ai.train import (atomic_save, check_resume, fingerprint, git_commit, pick_device, rng_state,
                      save_checkpoint, set_rng_state)

DEFAULTS = {
    "model": {"depth": 4, "heads": 8, "dropout": 0.1, "decay": True},
    "events": {"max_obs": 8, "group": "scene"},
    "train": {"steps": 20000, "batch_size": 64, "lr": 3e-4, "weight_decay": 0.05, "warmup_steps": 500,
              "het_samples": 10, "sev_weight": 0.5, "balance": True, "ckpt_every": 500, "keep": 2,
              "eval_every": 1000, "seed": 0, "max_hours": 10.0, "max_steps_per_session": None,
              "device": "auto"},
}


def load_config(path) -> dict:
    cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    for section, vals in DEFAULTS.items():
        cfg[section] = {**vals, **(cfg.get(section) or {})}
    return cfg


def prepare_events(cfg: dict, log=print) -> tuple[dict, dict, dict, dict]:
    ev_dir = Path(cfg["out"]["events_dir"])
    meta_p = ev_dir / "events_meta.json"
    if meta_p.exists():
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        if meta.get("source") == {"label_map": cfg["label_map"], "events": cfg["events"],
                                  "datasets": cfg["data"]["datasets"]}:
            return (*(load_batch(ev_dir / f"{s}.pt") for s in ("train", "val", "test")), meta)
        log("event config changed: rebuilding events")
    ev_dir.mkdir(parents=True, exist_ok=True)
    meta = {"source": {"label_map": cfg["label_map"], "events": cfg["events"],
                       "datasets": cfg["data"]["datasets"]}, "splits": {}}
    out = []
    for split in ("train", "val", "test"):
        files = load_split(Path(cfg["data"]["embeddings_dir"]), cfg["data"]["datasets"], split)
        b = build_events(files, cfg["label_map"], cfg["events"]["max_obs"], cfg["events"]["group"])
        m = b.pop("meta")
        meta["splits"][split] = m
        save_batch(b, ev_dir / f"{split}.pt")
        out.append(b)
    meta_p.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return (*out, meta)


def step_batch(n: int, labels: np.ndarray, bs: int, seed: int, step: int, balance: bool) -> np.ndarray:
    rng = np.random.default_rng([seed, step])
    if not balance:
        return rng.integers(0, n, bs)
    counts = np.bincount(labels, minlength=labels.max() + 1).astype(float)
    p = 1.0 / counts[labels]
    return rng.choice(n, size=bs, p=p / p.sum())


def train(cfg: dict, resume: bool = True, log=print) -> dict:
    t, out = cfg["train"], cfg["out"]
    tr, va, te, meta = prepare_events(cfg, log)
    dim = tr["emb"].shape[-1]
    device = pick_device(t["device"])
    ckdir = Path(out["checkpoint_dir"])
    latest = ckdir / "latest.pt"
    state = torch.load(latest, map_location="cpu", weights_only=False) if resume and latest.exists() else None
    fp = fingerprint({**cfg, "train": {k: t[k] for k in ("steps", "batch_size", "lr", "seed", "balance",
                                                         "het_samples", "sev_weight")}},
                     ("data", "label_map", "events", "model", "train"))
    check_resume(state, fp, ckdir)

    torch.manual_seed(t["seed"])
    model = FusionClassifier(dim=dim, num_types=len(INCIDENT_TYPES), **cfg["model"]).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=t["lr"], weight_decay=t["weight_decay"])
    total, warm = int(t["steps"]), t["warmup_steps"]
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: min(1.0, (s + 1) / max(1, warm)) * 0.5 * (1 + math.cos(math.pi * min(1.0, s / total))))
    start, history, elapsed_prev = 0, [], 0.0
    if state:
        model.load_state_dict(state["model"])
        opt.load_state_dict(state["optimizer"])
        sched.load_state_dict(state["scheduler"])
        set_rng_state(state["rng"])
        start, history, elapsed_prev = state["step"], state["history"], state.get("elapsed_s", 0.0)
        log(f"resumed from step {start}/{total}")

    t0 = time.time()

    def snapshot(step):
        return {"model": model.state_dict(), "optimizer": opt.state_dict(), "scheduler": sched.state_dict(),
                "scaler": {}, "rng": rng_state(), "step": step, "config": cfg, "history": history,
                "elapsed_s": elapsed_prev + time.time() - t0, "fingerprint": fp}

    labels = tr["type"].numpy()
    n = len(labels)
    step = start
    model.train()
    while step < total:
        if (t["max_steps_per_session"] and step - start >= t["max_steps_per_session"]) or \
                (time.time() - t0) / 3600 > t["max_hours"]:
            log(f"session limit reached at step {step}; re-run to continue")
            break
        idx = torch.from_numpy(step_batch(n, labels, t["batch_size"], t["seed"], step, t["balance"]))
        b = {k: v.to(device) for k, v in subset(tr, idx).items()}
        loss, parts = heads_loss(model(b), b["type"], b["severity"], t["sev_weight"], t["het_samples"])
        opt.zero_grad(set_to_none=True)
        loss.backward()
        nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        sched.step()
        step += 1
        if step % 100 == 0 or step == total:
            log(f"step {step}/{total} loss={loss.item():.4f} {parts}")
        if t["eval_every"] and step % t["eval_every"] == 0:
            model.cpu()
            probs = torch.softmax(eval_logits(model, va), -1)
            cm = classification_metrics(probs, va["type"])
            history.append({"step": step, "val_macro_f1": cm["macro_f1"], "val_ece_15": cm["ece_15"]})
            model.to(device).train()
        if step % t["ckpt_every"] == 0 and step < total:
            save_checkpoint(ckdir, snapshot(step), step, t["keep"])
    save_checkpoint(ckdir, snapshot(step), step, t["keep"])

    finished = step >= total
    provenance = {}
    enc_metrics = cfg["data"].get("encoder_metrics")
    if enc_metrics and Path(enc_metrics).exists():
        provenance = json.loads(Path(enc_metrics).read_text(encoding="utf-8")).get("data", {})
    synthetic = bool(cfg.get("synthetic", False) or provenance.get("synthetic", False))
    data = {"datasets": cfg["data"]["datasets"], "manifest_sha256": provenance.get("manifest_sha256", {}),
            "synthetic": synthetic, "label_map": cfg["label_map"], "events": meta["splits"],
            "temporal_signal": False}
    result = {"job": cfg.get("job", "train_fusion"), "finished": finished, "step": step, "total_steps": total,
              "synthetic": synthetic, "device": str(device), "git_commit": git_commit(),
              "updated_at": datetime.now(timezone.utc).isoformat(), "data": data, "config": cfg,
              "history": history}
    if finished:
        model.cpu().eval()
        temperature = fit_temperature(eval_logits(model, va), va["type"])
        result["temperature"] = temperature
        for name, b in (("val", va), ("test", te)):
            probs = torch.softmax(eval_logits(model, b) / temperature, -1)
            cm = classification_metrics(probs, b["type"])
            result[name] = {k: cm[k] for k in ("n", "accuracy", "macro_f1", "roc_auc_ovr", "ece_15", "per_class")}
        atomic_save({"model": model.state_dict(), "config": model.config, "temperature": temperature,
                     "data": data, "step": step}, ckdir / "fusion_final.pt")
        result["checkpoint"] = str(ckdir / "fusion_final.pt")
    mp = Path(out["metrics"])
    mp.parent.mkdir(parents=True, exist_ok=True)
    mp.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ai.train_fusion")
    ap.add_argument("--config", required=True)
    ap.add_argument("--resume", action="store_true")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    pre = cfg.get("smoke_prereq")   # CPU smoke: produce T37 smoke embeddings if missing
    if pre and not any(Path(cfg["data"]["embeddings_dir"]).glob("*_train.pt")):
        from ai import train as enc_train
        enc_train.main(["--config", pre, "--resume"])
    res = train(cfg, resume=a.resume)
    print(json.dumps({k: res.get(k) for k in ("finished", "step", "total_steps", "device", "temperature")}, indent=2))
    if res.get("test"):
        print("test macro_f1", res["test"]["macro_f1"], "ece", res["test"]["ece_15"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
