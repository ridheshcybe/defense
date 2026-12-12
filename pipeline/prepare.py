"""Colab job T52: download + preprocess every dataset, resumable.

    python -m pipeline.prepare --config configs/colab/preprocess.yaml
    python -m pipeline.prepare --config configs/colab/preprocess_smoke.yaml   # CPU smoke

For each dataset in the job config:
  1. skip it if `<out_root>/<name>/stats.json` exists with the same config hash (resume);
  2. download it if it is auto-downloadable and `download: true` (resumable, verified);
     a manual dataset whose raw folder is missing is recorded as `missing_manual`;
  3. preprocess into `<out_root>/.staging/` and rename into place (atomic per dataset,
     so a disconnect never leaves a half-written dataset that looks finished);
  4. rewrite the metrics JSON after every dataset (the job's checkpoint).

One dataset failing does not stop the others; its error is recorded and the exit code is 1.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import traceback
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import yaml

from pipeline import datasets as ds
from pipeline import preprocess as pp


def config_hash(cfg: pp.Config) -> str:
    return hashlib.sha256(json.dumps(asdict(cfg), sort_keys=True, default=list).encode()).hexdigest()[:16]


def git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                              timeout=10).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def resolve_cfg(entry: str, config_dir: Path) -> pp.Config:
    p = Path(entry)
    if p.suffix not in (".yaml", ".yml"):
        p = config_dir / f"{entry}.yaml"
    return pp.load_config(p)


def done_already(out_root: Path, cfg: pp.Config) -> dict | None:
    stats_p = out_root / cfg.dataset / "stats.json"
    if not stats_p.exists():
        return None
    stats = json.loads(stats_p.read_text(encoding="utf-8"))
    return stats if stats.get("config_hash") == config_hash(cfg) else None


def prepare_one(cfg: pp.Config, raw_root: Path, out_root: Path, download: bool) -> dict:
    prev = done_already(out_root, cfg)
    if prev:
        return {"status": "skipped_done", "counts": prev["counts"], "manifest_sha256": prev["manifest_sha256"]}

    raw = None
    if cfg.reader != "synthetic":
        raw = raw_root / cfg.dataset
        spec = ds.REGISTRY.get(cfg.dataset)
        if download and spec is not None and spec.auto:
            rc = ds.main(["download", cfg.dataset, "--root", str(raw_root)])
            if rc != 0:
                return {"status": "download_failed", "exit_code": rc}
        if not raw.exists():
            steps = spec.manual_steps if spec else ""
            return {"status": "missing_manual" if spec and not spec.auto else "missing_raw", "steps": steps}

    staging = out_root / ".staging"
    stats = pp.run(cfg, raw, staging, overwrite=True)
    stats["config_hash"] = config_hash(cfg)
    (staging / cfg.dataset / "stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    final = out_root / cfg.dataset
    if final.exists():
        shutil.rmtree(final)               # stale output from a different config
    (staging / cfg.dataset).replace(final)
    return {"status": "done", "counts": stats["counts"], "manifest_sha256": stats["manifest_sha256"],
            "dropped_leakage": stats["dropped_leakage"], "dropped_quality": stats["dropped_quality"]}


def run_job(job: dict, config_dir: Path) -> dict:
    raw_root, out_root = Path(job["raw_root"]), Path(job["out_root"])
    metrics_p = Path(job["metrics"])
    metrics_p.parent.mkdir(parents=True, exist_ok=True)
    out_root.mkdir(parents=True, exist_ok=True)
    metrics = {"job": job.get("name", "preprocess"), "git_commit": git_commit(),
               "started_at": datetime.now(timezone.utc).isoformat(), "synthetic": job.get("synthetic", False),
               "datasets": {}}
    for entry in job["datasets"]:
        cfg = resolve_cfg(entry, config_dir)
        print(f"== {cfg.dataset}", flush=True)
        try:
            res = prepare_one(cfg, raw_root, out_root, job.get("download", True))
        except Exception as e:  # keep going: one bad dataset must not lose the others
            res = {"status": "error", "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-2000:]}
        res["config_hash"] = config_hash(cfg)
        metrics["datasets"][cfg.dataset] = res
        metrics["updated_at"] = datetime.now(timezone.utc).isoformat()
        metrics_p.write_text(json.dumps(metrics, indent=2), encoding="utf-8")   # checkpoint
        print(f"   {res['status']} {res.get('counts', '')}", flush=True)
    return metrics


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m pipeline.prepare")
    ap.add_argument("--config", required=True)
    ap.add_argument("--config-dir", default="configs/preprocess", help="where dataset configs live")
    ap.add_argument("--raw-root"), ap.add_argument("--out-root"), ap.add_argument("--metrics")
    a = ap.parse_args(argv)
    job = yaml.safe_load(Path(a.config).read_text(encoding="utf-8"))
    for k in ("raw_root", "out_root", "metrics"):
        if getattr(a, k):
            job[k] = getattr(a, k)
    metrics = run_job(job, Path(a.config_dir))
    bad = [k for k, v in metrics["datasets"].items() if v["status"] in ("error", "download_failed", "missing_raw")]
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
