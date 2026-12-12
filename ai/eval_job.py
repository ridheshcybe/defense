"""Colab job T39: full evaluation of the trained fusion model + model registration.

    python -m ai.eval_job --config configs/eval_fusion.yaml
    python -m ai.eval_job --config configs/eval_fusion_smoke.yaml      # CPU smoke

1. Runs `ai.evaluate` on `fusion_final.pt` with the cached test events (temperature
   re-fitted on val only): macro-F1, ROC-AUC, ECE, NLL, Brier, uncertainty, latency on CPU and
   GPU, ablations (each modality removed, temporal decay off). Skipped if the metrics file
   already belongs to the same checkpoint bytes (re-runnable).
2. Registers the model in the registry with the encoder as companion file. Real (non-synthetic)
   runs are promoted to production if `promote: true`; synthetic runs are registered only when
   `allow_synthetic: true` and are never promoted.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

from ai import evaluate as ev
from ai.registry import Registry, RegistryError, sha256_file

DEFAULTS = {"passes": 20, "latency_runs": 100, "promote": True, "allow_synthetic": False, "name": "fusion"}


def load_config(path) -> dict:
    return {**DEFAULTS, **yaml.safe_load(Path(path).read_text(encoding="utf-8"))}


def run(cfg: dict, log=print) -> dict:
    ck, out = Path(cfg["checkpoint"]), Path(cfg["metrics_out"])
    if not ck.exists():
        raise FileNotFoundError(f"{ck} not found: run job T38 (train_fusion) to completion first")
    ck_sha = sha256_file(ck)
    prev = json.loads(out.read_text(encoding="utf-8")) if out.exists() else None
    if prev and prev.get("checkpoint_sha256") == ck_sha:
        log(f"evaluation already done for this checkpoint: {out}")
        metrics = prev
    else:
        args = ["--checkpoint", str(ck), "--data", str(cfg["test_data"]), "--out", str(out),
                "--passes", str(cfg["passes"]), "--latency-runs", str(cfg["latency_runs"])]
        if cfg.get("val_data"):
            args += ["--val", str(cfg["val_data"])]
        ev.main(args)
        metrics = json.loads(out.read_text(encoding="utf-8"))
        metrics["checkpoint_sha256"] = ck_sha
        out.write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    reg = Registry(cfg["registry"])
    companions = {k: v for k, v in (cfg.get("companions") or {}).items() if v}
    missing = [k for k, v in companions.items() if not Path(v).exists()]
    if missing:
        raise FileNotFoundError(f"companion files missing: {missing}")
    synthetic = bool(metrics.get("synthetic"))
    entry = None
    if synthetic and not cfg["allow_synthetic"]:
        log("synthetic metrics: not registered (allow_synthetic is false)")
    else:
        try:
            entry = reg.register(cfg["name"], ck, out, allow_synthetic=cfg["allow_synthetic"],
                                 promote=cfg["promote"] and not synthetic, companions=companions,
                                 notes=cfg.get("notes", ""))
            log(f"registered {entry['name']} v{entry['version']} ({entry['stage']})")
        except RegistryError as e:
            raise RuntimeError(f"registration failed: {e}") from e
    m = metrics["metrics"]
    return {"metrics_file": str(out), "synthetic": synthetic, "macro_f1": m["macro_f1"],
            "roc_auc_ovr": m["roc_auc_ovr"], "ece_15": m["ece_15"], "latency": metrics.get("latency"),
            "ablations": {k: round(v["delta_macro_f1"], 4) for k, v in (metrics.get("ablations") or {}).items()},
            "registered": entry and {"version": entry["version"], "stage": entry["stage"]}}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ai.eval_job")
    ap.add_argument("--config", required=True)
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    pre = cfg.get("smoke_prereq")   # CPU smoke: run the T38 smoke (which runs the T37 smoke) if needed
    if pre and not Path(cfg["checkpoint"]).exists():
        from ai import train_fusion
        train_fusion.main(["--config", pre, "--resume"])
    print(json.dumps(run(cfg), indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
