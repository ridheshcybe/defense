# Colab runbook

One section per GPU job. Each job: open the notebook in Colab → Runtime → Change runtime
type → GPU → Run all. Confirm the first cell prints a GPU name; if it says CPU, stop.

All persistent state lives in Google Drive at `/content/drive/MyDrive/sentinelfusion/`:

```
sentinelfusion/
  data/raw/         # downloaded datasets (never modified)
  data/processed/   # tiles + manifest.csv
  checkpoints/<job>/
  results/<job>_metrics.json   # copy this back into the repo's results/
```

_Jobs are added below as they are built._

## Downloading public datasets (T50)

Run in a Colab cell (CPU runtime is fine) after mounting Drive, or locally:

```
python -m pipeline.datasets list                      # what exists, auto vs MANUAL, licence
python -m pipeline.datasets plan sen2fire             # file list + total size, no download
python -m pipeline.datasets download sen2fire --root /content/drive/MyDrive/sentinelfusion/data/raw
```

- Downloads resume (`.part` files) and are checksum-verified; re-running skips finished files.
- Existing files are never overwritten (data/raw is write-once).
- Large sets have a default subset (`--all` for everything, `--include "<glob>"` to choose).
- Each dataset folder gets an append-only `SOURCE.jsonl` (one line per run: URLs, sizes, checksums, licence).

## Manual downloads (gated, retracted or script-blocked data)

The downloader prints these steps and exits with code 2 for these datasets. Put files in
`/content/drive/MyDrive/sentinelfusion/data/raw/<id>/` (and `data/raw/<id>/` locally if you
want local smoke tests on real data). Nothing else needs copying back into the repo.

### Manual: HySpecNet-11k (`hyspecnet11k`)
Status on 2026-12-12: a Dryad record says the dataset was **retracted for licensing issues**;
other catalogues list it as CC0. Do not use it until the licence is clear.
1. Open https://hyspecnet.rsim.berlin and check the current download and licence terms.
2. If it is available and the licence allows research use, download the archives (~64 GB
   total, 10 parts of ~6 GB plus splits) into `data/raw/hyspecnet11k/`.
3. Generate the `*-DATA.npy` files with the authors' HySpecNet Tools notebook, as they describe.
4. Tell the agent: "HySpecNet-11k is on Drive" and record the licence you saw.

### Manual: Indian Pines (`indian_pines`) and Salinas (`salinas`)
The host returns 403 to scripted downloads. In a browser open
https://www.ehu.eus/ccwintco/index.php/Hyperspectral_Remote_Sensing_Scenes and download
`Indian_pines_corrected.mat`, `Indian_pines_gt.mat`, `Salinas_corrected.mat`, `Salinas_gt.mat`
(~40 MB total). Copy them to `data/raw/indian_pines/` and `data/raw/salinas/` on Drive.

### Manual: HYPSO-1 (`hypso1_slc`), MDAS (`mdas`), oil slicks (`med_oil_slicks`)
- HYPSO-1: https://www.ntnu.edu/smallsat/labeld-data (or DataverseNO DOI 10.18710/ZR0MVS).
- MDAS: mediaTUM DOI 10.14459/2022mp1657312.
- Oil slicks: PANGAEA DOI 10.1594/PANGAEA.980773.
Check each licence on the landing page and note it in docs/DATASETS.md.

### Manual: Ticino (`ticino`)
No public repository found; it must be requested from the authors (Barbato et al., ESWA 2024).
Optional: the pipeline works without it.

## All jobs in one notebook (`notebooks/full_pipeline.ipynb`), recommended

Runs T52 → T37 → T38 → T39 in order in one notebook (built by `scripts/build_full_notebook.py`;
the per-job notebooks below still work on their own). GPU check, Drive mount, clone and install
run once; then each stage runs, and **a finished stage is skipped** (preprocessing skips finished
datasets, a training stage is skipped once its metrics say `finished: true`, evaluation is
idempotent). A training stage that hits its 10 h session cap halts the notebook with a message:
Run all again in a new session and it continues from the checkpoint. Total GPU time is the sum
of the jobs below, so expect several Colab sessions. To redo a finished stage, delete its
`results/<job>_metrics.json` on Drive. Copy back: everything listed in the last cell (the same
files as the per-job sections).

## Job T52: preprocess all datasets (`notebooks/preprocess.ipynb`)

| | |
|---|---|
| GPU | Any (T4 is fine). The job is download/IO bound; the GPU check is the project rule for every job. |
| Time | ~30-60 min first run (≈9 GB of downloads + tiling). Re-runs skip finished datasets. |
| Reads | `MyDrive/sentinelfusion/data/raw/<dataset>/` (downloads land here) |
| Writes | `MyDrive/sentinelfusion/data/processed/<dataset>/{tiles/, manifest.csv, stats.json}` |
| Copy back | `MyDrive/sentinelfusion/results/preprocess_metrics.json` → repo `results/preprocess_metrics.json` |

Steps:
1. Open `notebooks/preprocess.ipynb` in Colab (File → Open notebook → GitHub, or upload it).
2. Cell 3 already points at https://github.com/ridheshcybe/defense (if the repo becomes private, use a read-only token URL).
3. Runtime → Change runtime type → GPU. Runtime → Run all. Cell 1 must print a GPU name.
4. If Colab disconnects: reconnect and Run all again. It resumes.
5. Optional, before step 3: put the manual datasets (Indian Pines, Salinas; see above) in
   `data/raw/`. Without them they are listed as `missing_manual`, which is fine.
6. Copy the metrics JSON back (row above) and tell the agent.

Datasets in this job (edit `configs/colab/preprocess.yaml` to change): sen1floods11 (hand-labelled
S2, official splits), marida (official splits), sen2fire (paper scene splits), indian_pines and
salinas (spatial block splits). Local CPU smoke test of the same code path:
`python -m pipeline.prepare --config configs/colab/preprocess_smoke.yaml`.

## Evaluation CLI (T62; used by job T39)

```
python -m ai.evaluate --checkpoint <ckpt.pt> --data <test.pt> --val <val.pt> --out results/<job>_metrics.json
python -m ai.evaluate --smoke --out results/evaluate_smoke_metrics.json   # CPU, synthetic, git-ignored
```
Reports macro-F1, one-vs-rest ROC-AUC, ECE (15 bins), NLL, Brier, severity MAE, uncertainty
(mean, and how well it flags errors), p50/p95 latency on CPU (and GPU when present), and
ablations (each modality removed, temporal decay off). Temperature is fitted on `--val` only.

## Job T37: encoder pre-training (`notebooks/train_encoder.ipynb`)

| | |
|---|---|
| Needs | Job T52 finished (processed tiles on Drive). Datasets without tiles are skipped and listed in the metrics. |
| GPU | T4 or better. AMP is on (bf16 where supported, else fp16). |
| Time | Estimate ~3-8 h on a T4 for 30 epochs over the T52 datasets (not yet measured). Each session stops cleanly after `max_hours: 10`; Run all again to continue. |
| Reads | `MyDrive/sentinelfusion/data/processed/<dataset>/` |
| Writes | `MyDrive/sentinelfusion/checkpoints/train_encoder/{latest.pt, step_*.pt, encoder_final.pt}`, `MyDrive/sentinelfusion/data/embeddings/train_encoder/<dataset>_<split>.pt` (input to T38) |
| Copy back | `MyDrive/sentinelfusion/results/train_encoder_metrics.json` → repo `results/train_encoder_metrics.json` |

Steps:
1. Open `notebooks/train_encoder.ipynb` in Colab. Runtime → Change runtime type → GPU. Run all.
2. Cell 1 must print a GPU name. Cell 5 prints `resumed from step N` on every run after the first.
3. When cell 6 shows `finished: True`, copy the metrics JSON back and tell the agent.
   If it shows `finished: False`, the session limit was reached: Run all again.

What it trains: one shared hyperspectral/multispectral encoder (band-count agnostic) with a
segmentation head per dataset plus a shared masked-band reconstruction head. Checkpoints every
500 steps hold model, optimizer, scheduler, AMP scaler, step and RNG states, and the batch for
each step is fixed by (seed, step), so a resumed run continues exactly where it stopped.
Local CPU smoke test of the same code path:
`python -m ai.train --config configs/train_encoder_smoke.yaml --resume`.

## Job T38: fusion + incident heads (`notebooks/train_fusion.ipynb`)

| | |
|---|---|
| Needs | Job T37 finished (embedding files on Drive). |
| GPU | Any (T4 is plenty: the model sees 256-d embeddings, not pixels). |
| Time | Estimate under 1 h for 20k steps (not yet measured). Session cap 10 h; Run all to resume. |
| Reads | `MyDrive/sentinelfusion/data/embeddings/train_encoder/<dataset>_<split>.pt` |
| Writes | `MyDrive/sentinelfusion/data/events/train_fusion/{train,val,test}.pt, events_meta.json`, `MyDrive/sentinelfusion/checkpoints/train_fusion/{latest.pt, step_*.pt, fusion_final.pt}` |
| Copy back | `MyDrive/sentinelfusion/results/train_fusion_metrics.json` → repo `results/train_fusion_metrics.json` |

Steps: open the notebook, GPU runtime, Run all; repeat until cell 6 shows `finished: True`;
copy the metrics JSON back and tell the agent.

What to know about the labels (also in the metrics JSON):
- Incident labels come from pixel masks: flood = Sen1Floods11 water, wildfire = Sen2Fire fire,
  algal_bloom = MARIDA dense/sparse sargassum (a **proxy**, not a true algal-bloom label).
  oil_spill, industrial_plume and landslide have no public labels yet, so the model never sees them.
- Severity labels do not exist in these datasets: severity is trained only as 0 for `none`.
- Every observation has age 0 (single acquisitions), so temporal decay is not exercised by this
  data (`temporal_signal: false`).
- Changing the label map, events, model or training settings and resuming into the same
  checkpoint folder is refused; use a new `checkpoint_dir` (or delete the old one).
Local CPU smoke test: `python -m ai.train_fusion --config configs/train_fusion_smoke.yaml --resume`.

## Job T39: evaluation + model registry (`notebooks/eval_fusion.ipynb`)

| | |
|---|---|
| Needs | Job T38 finished (`checkpoints/train_fusion/fusion_final.pt`) and T37's `encoder_final.pt`. |
| GPU | Any. Latency is reported for GPU and CPU (20 MC-dropout passes, as the API serves it). |
| Time | Estimate under 15 min (not yet measured). |
| Reads | fusion + encoder checkpoints, `data/events/train_fusion/{val,test}.pt` |
| Writes | `results/fusion_eval_metrics.json`, `results/registry.json` (fusion v1, promoted to production) |

Copy back into the repo, keeping the same relative layout (registry paths are relative to `results/`):

| From `MyDrive/sentinelfusion/` | To repo |
|---|---|
| `results/fusion_eval_metrics.json` | `results/fusion_eval_metrics.json` (commit) |
| `results/registry.json` | `results/registry.json` (commit) |
| `checkpoints/train_fusion/fusion_final.pt` | `checkpoints/train_fusion/fusion_final.pt` (git-ignored) |
| `checkpoints/train_encoder/encoder_final.pt` | `checkpoints/train_encoder/encoder_final.pt` (git-ignored) |

Then run `python -m ai.registry verify` locally: it must print `registry OK`. The API (T65) serves
the production entry and refuses checkpoints whose bytes differ from the registered hashes.
The test set is used only here; the temperature is fitted on val. Paper tables are filled from
`fusion_eval_metrics.json` only. Local CPU smoke: `python -m ai.eval_job --config configs/eval_fusion_smoke.yaml`.
