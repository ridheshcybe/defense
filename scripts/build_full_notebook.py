"""Build notebooks/full_pipeline.ipynb: the four Colab jobs (T52, T37, T38, T39) in one notebook.

    python scripts/build_full_notebook.py

Setup (GPU check, Drive mount, clone, install) runs once, then each stage runs in order.
Every stage is resumable on its own, and a stage that has already finished is skipped, so
after a disconnect the user just clicks Run all again. A stage that stops early (the
session time cap) halts the notebook with a clear message instead of starting the next
stage on incomplete inputs. The separate per-job notebooks stay in notebooks/ too.
"""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "notebooks" / "full_pipeline.ipynb"


def md(text: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip("\n").splitlines(keepends=True)}


def code(text: str) -> dict:
    return {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [],
            "source": text.strip("\n").splitlines(keepends=True)}


CELLS = [
    md("""
# SentinelFusion · full Colab pipeline (T52 → T37 → T38 → T39)
All four GPU jobs in one notebook: **preprocess → encoder pre-training → fusion + incident heads →
evaluation + registry**. All logic lives in the repo's CLIs; this notebook only calls them in order.

**How to run:** Runtime → Change runtime type → **GPU**, then **Run all**.

- Every stage resumes from Drive, and a finished stage is skipped. After a disconnect or the
  session limit, just **Run all** again; it picks up where it stopped.
- Each training stage stops cleanly after 10 h. When that happens the notebook halts with a
  message; Run all again in a new session.
- Everything is written under `MyDrive/sentinelfusion/` (data, checkpoints, results).
- To redo a finished stage, delete its metrics file in `MyDrive/sentinelfusion/results/`.

The last cell lists the files to copy back into the repo (see `docs/COLAB_RUNBOOK.md`).
"""),
    code("""
# 1. GPU check: fail loudly on CPU (project rule for every Colab job).
import subprocess
out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                     capture_output=True, text=True)
if out.returncode != 0 or not out.stdout.strip():
    raise SystemExit("NO GPU: Runtime -> Change runtime type -> GPU, then Run all again.")
print("GPU:", out.stdout.strip())
"""),
    code("""
# 2. Mount Google Drive BEFORE any work, so all state survives disconnects.
from google.colab import drive
drive.mount("/content/drive")
import os
BASE = "/content/drive/MyDrive/sentinelfusion"
for d in ("data/raw", "data/processed", "results", "checkpoints"):
    os.makedirs(f"{BASE}/{d}", exist_ok=True)
"""),
    code("""
# 3. Clone or update the repo (always the latest main from GitHub).
REPO_URL = "https://github.com/ridheshcybe/defense.git"
BRANCH = "main"
REPO = "/content/sentinelfusion"
import os, subprocess
if os.path.isdir(f"{REPO}/.git"):
    subprocess.run(["git", "-C", REPO, "fetch", "origin", BRANCH], check=True)
    subprocess.run(["git", "-C", REPO, "reset", "--hard", f"origin/{BRANCH}"], check=True)
else:
    subprocess.run(["git", "clone", "--depth", "1", "-b", BRANCH, REPO_URL, REPO], check=True)
%cd {REPO}
!git log --oneline -1
"""),
    code("""
# 4. Install pinned requirements (torch is preinstalled on Colab with CUDA; keep it).
!pip install -q -e ".[data]"
import torch; print("torch", torch.__version__, "cuda", torch.cuda.is_available())
"""),
    code("""
# 5. Helpers: run a stage with live output, and read a stage's metrics file from Drive.
import json, os, subprocess, sys

def run(*args):
    # Stream the stage's output into the notebook line by line (Colab does not show output a
    # child process writes straight to the terminal) and repeat the end of it on failure.
    print("$ python", " ".join(args), flush=True)
    env = {**os.environ, "PYTHONUNBUFFERED": "1"}
    p = subprocess.Popen([sys.executable, *args], cwd=REPO, env=env, text=True, bufsize=1,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    tail = []
    for line in p.stdout:
        print(line, end="", flush=True)
        tail = (tail + [line])[-40:]
    rc = p.wait()
    if rc != 0:
        print("\\n----- last lines of the failed stage -----\\n" + "".join(tail))
        raise SystemExit(f"Stage failed (exit {rc}): see the error just above. "
                         "Paste it to the agent if it is not clear, then Run all again.")

def metrics(name):
    p = f"{BASE}/results/{name}"
    return json.load(open(p)) if os.path.exists(p) else None

def finished(name):
    m = metrics(name)
    return bool(m and m.get("finished") and not m.get("synthetic"))

def stop_if_unfinished(name, stage):
    m = metrics(name) or {}
    if not m.get("finished"):
        raise SystemExit(f"{stage} stopped at step {m.get('step')} / {m.get('total_steps')} "
                         "(session limit). Run all again to continue from the checkpoint.")
"""),
    md("""
## Stage 1 · T52 preprocess all datasets
Downloads the public datasets and builds tiles in `data/processed/`. Finished datasets are skipped.
Indian Pines and Salinas need a manual download (see the runbook); without them they show
`missing_manual`, which does not stop the pipeline.
"""),
    code("""
# 6. Preprocess (resumable per dataset; metrics rewritten after every dataset).
run("-m", "pipeline.prepare", "--config", "configs/colab/preprocess.yaml")
m = metrics("preprocess_metrics.json")
for name, r in m["datasets"].items():
    print(f"{name:14} {r['status']:15} {r.get('counts', '')}")
if not any(r["status"] in ("done", "skipped_done") for r in m["datasets"].values()):
    raise SystemExit("No dataset was preprocessed; the training stages need at least one.")
"""),
    md("""
## Stage 2 · T37 encoder pre-training
Resumes from `checkpoints/train_encoder/latest.pt` (checkpoint every 500 steps). Skipped once finished.
"""),
    code("""
# 7. Train the encoder (auto-resume), or skip if already finished.
if finished("train_encoder_metrics.json"):
    print("Encoder already finished: skipping.")
else:
    run("-m", "ai.train", "--config", "configs/train_encoder.yaml", "--resume")
stop_if_unfinished("train_encoder_metrics.json", "Encoder training")
m = metrics("train_encoder_metrics.json")
print("finished:", m["finished"], "step", m["step"], "/", m["total_steps"], "device", m["device"])
for name, r in (m.get("test") or {}).items():
    print(f"{name:14} test mIoU={r['miou']} pixel_acc={r['pixel_acc']:.3f} recon_mse={r['recon_mse']:.4f}")
"""),
    md("""
## Stage 3 · T38 fusion transformer + incident heads
Builds events from the encoder embeddings (cached on Drive) and trains. Resumes from
`checkpoints/train_fusion/latest.pt`. Skipped once finished.
"""),
    code("""
# 8. Train fusion + heads (auto-resume), or skip if already finished.
if finished("train_fusion_metrics.json"):
    print("Fusion already finished: skipping.")
else:
    run("-m", "ai.train_fusion", "--config", "configs/train_fusion.yaml", "--resume")
stop_if_unfinished("train_fusion_metrics.json", "Fusion training")
m = metrics("train_fusion_metrics.json")
print("finished:", m["finished"], "step", m["step"], "/", m["total_steps"], "device", m["device"])
if m.get("test"):
    t = m["test"]
    print(f"test macro_f1={t['macro_f1']:.3f} roc_auc={t['roc_auc_ovr']} ece={t['ece_15']:.3f} T={m['temperature']:.2f}")
"""),
    md("""
## Stage 4 · T39 evaluation + model registry
Test-set metrics (temperature fitted on val only), latency on GPU and CPU, ablations, then
registration. Safe to re-run: skipped if it already belongs to the same checkpoint.
"""),
    code("""
# 9. Evaluate and register.
run("-m", "ai.eval_job", "--config", "configs/eval_fusion.yaml")
m = metrics("fusion_eval_metrics.json")
mm = m["metrics"]
print(f"macro_f1={mm['macro_f1']:.3f} roc_auc={mm['roc_auc_ovr']} ece={mm['ece_15']:.3f} n={mm['n']} synthetic={m['synthetic']}")
for lat in m["latency"]:
    print(f"latency {lat['device']}: p50={lat['p50_ms']:.1f} ms p95={lat['p95_ms']:.1f} ms ({lat['mc_passes']} MC passes)")
for k, v in (m.get("ablations") or {}).items():
    print(f"ablation {k:14} delta_macro_f1={v['delta_macro_f1']:+.3f}")
"""),
    code("""
# 10. Done. Files to copy back into the repo (same relative layout), or ask the agent to fetch them.
for f in ["results/preprocess_metrics.json", "results/train_encoder_metrics.json",
          "results/train_fusion_metrics.json", "results/fusion_eval_metrics.json", "results/registry.json",
          "checkpoints/train_encoder/encoder_final.pt", "checkpoints/train_fusion/fusion_final.pt"]:
    print(("OK      " if os.path.exists(f"{BASE}/{f}") else "MISSING ") + f"{BASE}/{f}  ->  <repo>/{f}")
"""),
]

NB = {
    "cells": CELLS,
    "metadata": {"accelerator": "GPU", "colab": {"provenance": []},
                 "kernelspec": {"display_name": "Python 3", "name": "python3"},
                 "language_info": {"name": "python"}},
    "nbformat": 4, "nbformat_minor": 0,
}

if __name__ == "__main__":
    OUT.write_text(json.dumps(NB, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print("wrote", OUT)
