# Dataset register

What each dataset is for, where it comes from, its licence, how big it is, and whether
`pipeline/datasets.py` (T50) may download it automatically.

Rules (from CLAUDE.md):
- Only **public, no-login** datasets get an automatic downloader. Gated, retracted or
  login-only data gets manual steps in `docs/COLAB_RUNBOOK.md` and is skipped by the script.
- Downloads land in `data/raw/<dataset_id>/` (write-once, never modified). Big data lives on
  Drive at `/content/drive/MyDrive/sentinelfusion/data/raw/`.
- CLI: `python -m pipeline.datasets list | plan <id> | download <id>` (see module docstring).
- Licence column: **Confirmed** means read on the dataset's own landing page or card.
  **Unconfirmed** means only seen on a third-party page or not found: check before any
  redistribution or publication, and cite the source paper in every case.

_Last checked: 2026-12-12. Sizes are approximate download sizes._

## 1. Hyperspectral (HS): encoder pre-training

| ID | Dataset | Sensor / content | Size | Licence | Access | Auto? |
|---|---|---|---|---|---|---|
| `indian_pines` | Indian Pines | AVIRIS, 145x145 px, 224 bands (200 corrected), 16 land-cover classes | ~7 MB | Academic use; no licence stated on host page (Unconfirmed) | `.mat` files from the EHU GIC "Hyperspectral Remote Sensing Scenes" page: https://www.ehu.eus/ccwintco/index.php/Hyperspectral_Remote_Sensing_Scenes | Manual (host returns 403 to scripts; browser download) |
| `salinas` | Salinas | AVIRIS, 512x217 px, 224 bands (204 corrected), 16 classes | ~26 MB | Same as Indian Pines (Unconfirmed) | Same EHU page | Manual (same as Indian Pines) |
| `hypso1_slc` | HYPSO-1 Sea-Land-Cloud | NTNU HYPSO-1 smallsat, ~120 bands, 200 scenes, 38 labelled (sea/land/cloud) | not checked | Open access; exact licence not found (Unconfirmed) | NTNU SmallSat Lab (https://www.ntnu.edu/smallsat/labeld-data); DataverseNO mirror DOI 10.18710/ZR0MVS (179 calibrated cubes, radiance files removed) | Manual (multi-file Dataverse; script prints steps) |
| `wyvern_open` | Wyvern Open Data Program | Dragonette, 23 bands 503-799 nm, ~5.3 m GSD | 4-7 GB per L1B scene (COG) | CC-BY-4.0 (STAC collection `license`, Confirmed) | https://opendata.wyvern.space ; STAC collection https://wyvern-odp.com/l1b/collection.json | Yes (STAC, selected scenes only) |
| `mdas` | MDAS (Augsburg) | HySpex HS + simulated EnMAP + Sentinel-2 + Sentinel-1 + DSM + OSM, same date (2018-05-07) | not checked | Open access on mediaTUM; data licence not read yet (Unconfirmed) | DOI 10.14459/2022mp1657312 (mediaTUM); code DOI 10.5281/zenodo.7428215 | Manual (mediaTUM download page) |
| `ticino` | Ticino | PRISMA HS + panchromatic, RGB, DTM; 1502 tiles, 1332 km2, 2 label sets | unknown | Not found (Unconfirmed) | Barbato et al., ESWA 2024, DOI 10.1016/j.eswa.2024.123600; no public repository found | Manual (request from authors) |
| `hyspecnet11k` | HySpecNet-11k | EnMAP, 11,483 patches 128x128, 224 bands, 30 m | ~64 GB | **Conflicting**: GEE catalog says CC0; a Dryad record says retracted for licensing issues | https://hyspecnet.rsim.berlin ; Dryad DOI 10.5061/dryad.fttdz08zh | **No: gated/retracted. Manual steps in COLAB_RUNBOOK.md** |

## 2. Multispectral (MS): encoder pre-training and live data

| ID | Dataset | Content | Size | Licence | Access | Auto? |
|---|---|---|---|---|---|---|
| `sentinel2_l2a` | Sentinel-2 L2A | 13 bands, 10-60 m, global, 5-day revisit | per tile ~1 GB (COG, read windows only) | Copernicus free and open data licence (Confirmed via ESA terms) | Earth Search STAC on AWS (`sentinel-2-l2a`); already used by the T53 collector | Yes (via `pipeline.collect` / STAC windows) |

## 3. Incident-labelled data: incident heads (T39)

Public HS/MS sets above are land-cover only. Incident heads need incident labels.

| ID | Incident type | Dataset | Content | Size | Licence | Access | Auto? |
|---|---|---|---|---|---|---|---|
| `sen1floods11` | flood | Sen1Floods11 | 4,831 chips 512x512, Sentinel-1 + Sentinel-2, hand + weak labels | ~1.6 GB for the default subset (hand-labelled + splits); full bucket larger | Not stated in repo README (Unconfirmed) | Public GCS bucket `gs://sen1floods11` (https://github.com/cloudtostreet/Sen1Floods11) | Yes (anonymous HTTPS from the public bucket) |
| `sen2fire` | wildfire | Sen2Fire | 2,466 patches 512x512, 12 S2 bands + S5P aerosol index, MODIS MOD14A1 labels | 6.3 GB | CC-BY-4.0 (Zenodo API, Confirmed) | Zenodo record 10881058 | Yes |
| `cabuar` | wildfire (burned area) | CaBuAr | pre/post-fire Sentinel-2 L2A, California, binary burned mask | 96 GB total; default subset `raw/patched/*` ~6 GB | CDLA-Permissive-2.0 (dataset card metadata, Confirmed 2026-12-12; older card said OpenRAIL) | Hugging Face `DarthReca/california_burned_areas` (needs `hdf5plugin`) | Yes |
| `marida` | algal_bloom proxy (sargassum), marine context | MARIDA | 1,381 S2 patches 256x256, 15 marine classes (debris, sargassum, ships, water types); no oil-spill class | 1.1 GB | CC-BY-4.0 (Zenodo API, Confirmed) | Zenodo record 5151941 | Yes |
| `med_oil_slicks` | oil_spill | Eastern Mediterranean oil slicks (Yang et al., ESSD 2025) | 3,225 oil objects in Sentinel-1 SAR, 2019, plus look-alikes | unknown | Paper CC BY 4.0; data licence on PANGAEA not read yet (Unconfirmed) | PANGAEA DOI 10.1594/PANGAEA.980773 | Manual (check format first) |

Gaps (no suitable public labels found yet): `industrial_plume`, `landslide`, and a direct
`algal_bloom` set. Until one is found these types are trained only on `synthetic` labels,
which are pipeline checks and must never appear in Paper 1 tables (see spec section 5).

## 4. Other modalities (RGB, VID, TXT)

RGB webcams and news text come from the T54/T55 collectors configured in
`configs/collectors.yaml` (user-supplied, licensed sources only). No public benchmark is
downloaded for them yet.

## Citation

Every dataset used in an experiment must be cited in Paper 1 with its source paper or DOI
as listed above. `results/*.json` must record the dataset IDs it was trained/evaluated on.
