# Hypotheses and experiments (T76, replaces the T47 experiment list)

_v0.1, 2026-12-13. Written before any real training result exists: the hypotheses,
metrics and success criteria below are fixed now, so results cannot be chosen after the
fact. Results cells stay `[DATA]` until the named `results/*.json` file exists (CLAUDE.md
data rules). Smoke and synthetic runs (`results/*smoke*`) are pipeline checks and never
fill a cell._

## Test data and protocol
- Splits: official splits where a dataset has them (Sen1Floods11, MARIDA, Sen2Fire scenes
  1-2 train / 3 val / 4 test), otherwise spatially blocked tiles with a leakage guard
  (`pipeline/preprocess.py`). Normalisation statistics from train only.
- Events (`ai/events.py`): up to 8 tiles of one scene, labelled from class histograms.
  Incident classes with real labels: `flood` (Sen1Floods11), `wildfire` (Sen2Fire),
  `algal_bloom` (MARIDA sargassum, **proxy**), plus `none`. No real labels exist for
  `oil_spill`, `industrial_plume`, `landslide` (`DATASETS.md`): they are not evaluated.
- Temperature is fitted on val only; all metrics are on test. MC dropout T = 20, as served.
- Baselines are computed from the same test split: majority class (predict the most
  frequent class) and class prior (predict training-set class frequencies).

## Limits of the public data (read before interpreting anything)
1. **Every real event has one modality.** Each dataset is one sensor, and no public set
   pairs HS and MS images of the same place and time with incident labels. So the
   *cross-modal* fusion gain cannot be measured on real data (H6 below).
2. **Every real age is 0.** No dataset has labelled multi-date sequences, so temporal
   decay is not exercised by real data (`temporal_signal: false` in the metrics; H7).
3. **No severity labels.** Severity is a documented rule (`API_CONTRACT.md`), not learned;
   `severity_mae` is `null` for real data and is not a hypothesis here.
4. **Algal bloom is a proxy** (floating sargassum). Claims must say "sargassum", not
   "algal bloom" in general.

## Hypotheses
| ID | Hypothesis | Experiment (job) | Metric (file -> key) | Success criterion | Status | Result |
|---|---|---|---|---|---|---|
| H1 | One band-count-agnostic encoder learns useful features from both HS (~200 bands) and MS (13 bands) | Encoder pre-training, supervised segmentation + masked band reconstruction (T37) | `train_encoder_metrics.json` -> `test.<dataset>.miou` | test mIoU above the majority-class baseline on every dataset | Waiting on Colab (T52 -> T37) | [DATA] |
| H2 | The fusion model detects the labelled incident types | Fusion + heads (T38), evaluation (T39) | `fusion_eval_metrics.json` -> `metrics.macro_f1`, `metrics.roc_auc_ovr`, `metrics.per_class` | macro-F1 above both baselines; ROC-AUC (one-vs-rest) > 0.5 for every evaluated class | Waiting on Colab (T38 -> T39) | [DATA] |
| H3 | Temperature scaling makes confidence trustworthy | T39 evaluation, with and without the fitted temperature | `metrics.ece_15` vs `metrics.uncalibrated.ece_15`; same for `nll` | calibrated ECE (15 bins) lower than uncalibrated, and <= 0.05 | Waiting on Colab (T39) | [DATA] |
| H4 | Reported uncertainty flags wrong answers | T39 evaluation | `metrics.uncertainty.{total,epistemic,aleatoric}.error_auroc`, `mean_wrong` vs `mean_correct` | total-uncertainty error-AUROC > 0.5 (target >= 0.7); `mean_wrong` > `mean_correct` | Waiting on Colab (T39) | [DATA] |
| H5 | The model's decision rests on the image evidence, not on class priors | Modality ablation (T39): mask one modality at test time | `ablations.without_MS.delta_macro_f1`, `ablations.without_HS.delta_macro_f1` | delta < 0 for each modality present in test | Waiting on Colab (T39) | [DATA] |
| H6 | Fusing modalities beats the best single modality | Needs events with >= 2 modalities of the same place and time | would be: macro-F1 of all-modality vs best single-modality model | not defined until such data exists | **Not testable** with public data (limit 1) | n/a |
| H7 | Down-weighting older observations (temporal decay) improves detection | Decay on vs off (T39 `ablations.decay_off`) | `ablations.decay_off.delta_macro_f1` | delta < 0 **on data with real ages** | **Not testable** on real data (limit 2); on current data the delta is 0 by construction and is reported only as a check | [DATA] (check only) |
| H8 | The real model is fast enough to serve on CPU | API benchmark (T67) | `latency_api.json` -> `scenarios.*.request_ms.p95`; `fusion_eval_metrics.json` -> `latency` | p95 < 1.5 s per request (spec section 7) | **Supported** for the production architecture with random weights (worst p95 307 ms, 802 ms on 1 thread); re-run with the trained model | `LATENCY.md` |
| H9 | Spatial context helps: events of up to 8 tiles beat single tiles | Second T38 + T39 run with `events.group: single` | `macro_f1` (scene) minus `macro_f1` (single), same test scenes | difference > 0 | Planned, optional (one extra Colab run) | [DATA] |

### How each ablation must be read
- `without_X` on single-modality events (limit 1) removes **all** evidence from events of
  that sensor, so the model falls back to its prior. H5 therefore measures reliance on
  the evidence, **not** what fusion adds. Never report it as a fusion gain.
- `decay_off` changes nothing when every age is 0; a non-zero delta on current data
  would indicate a bug.
- H6 and H7 can be demonstrated on synthetic events (`ai/synthetic.py`) to show that the
  mechanism works. Such runs are labelled `synthetic`, go in a clearly separate "mechanism
  check" note, and never in a results table.

## What would make H6 and H7 testable
- Co-registered HS + MS of the same incident within days: Wyvern open data (HS) +
  Sentinel-2 (MS) over the Sen2Fire / CaBuAr fire scenes or Sen1Floods11 flood events,
  matched by footprint and date, with the existing labels. Needs a matching script and a
  check of Wyvern's coverage of those sites (none done yet).
- Multi-date sequences: Sentinel-2 revisits (5 days) of the same labelled flood or fire,
  with the label valid only from the event date. This yields real ages for H7.

## Reproduce
1. Colab chain in `COLAB_RUNBOOK.md`: T52 preprocess -> T37 encoders -> T38 fusion ->
   T39 evaluation and registry. Copy the listed files back into `results/`.
2. H8 with the trained model: `python -m api.bench --registry results/registry.json
   --data-root data/processed`.
3. H9: copy `configs/train_fusion.yaml` with `events: {group: single}` and new
   `out` paths, run T38 and T39 again.
4. Fill each `[DATA]` cell from the named key, and set the status to Supported /
   Not supported. Keep failed hypotheses in the table.
