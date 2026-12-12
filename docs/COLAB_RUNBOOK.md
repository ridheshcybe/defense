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
