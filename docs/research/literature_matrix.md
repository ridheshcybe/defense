# Literature matrix (T85)

_Built 2026-12-13 from the 28 seed candidates in `seeds.yaml`. Metadata and abstracts were
fetched by `scripts/fetch_refs.py` (Crossref / DataCite / arXiv) into `seeds.json`. Each
row is filled **from the abstract only**; rows marked "metadata only" had no abstract in
the registry and say nothing beyond title and venue. Full texts were not read: before a
claim goes into the paper, check it in the PDF (column "Check")._

**Status: candidates.** The user confirms or removes each paper in `seeds.yaml`
(`confirmed: true`). Related Work cites only seed papers.

Legend: Unc = models predictive uncertainty; Time = uses observation time / sequences;
Multi = combines more than one sensor or modality. Y = stated in the abstract,
- = not stated (not the same as "does not").

## Datasets
| Key | Year, venue | Data / modality | Task | Unc | Time | Multi | Role in SentinelFusion | Check |
|---|---|---|---|---|---|---|---|---|
| bonafilia2020sen1floods11 | 2020, CVPR Workshops | Sentinel-1 + Sentinel-2 (metadata only) | Flood segmentation | - | - | Y (title: georeferenced S1/S2) | `flood` labels; official splits | Licence (not stated in repo); split protocol |
| xu2024sen2fire | 2024, IGARSS | Sentinel-2 (13 bands) + Sentinel-5P aerosol, 2,466 patches 512x512 | Wildfire detection | - | - | Y (S2 + S5P aerosol) | `wildfire` labels | Abstract: band subsets beat all bands, aerosol helps; compare with our all-band encoder |
| cambrin2024cabuar | 2023/24, IEEE GRS Magazine (DOI 10.1109/MGRS.2023.3292467 via arXiv) | Pre- and post-fire Sentinel-2 L2A, California, from 2015 | Burned-area delineation (binary segmentation) | - | Y (pre/post) | - | `wildfire` (burned area); pre/post pair = a real 2-date sequence | Whether pre/post dates give usable ages for H7 |
| kikaki2022marida | 2022, PLOS ONE | Sentinel-2; Marine Debris vs Sargassum, ships, foam, water types, clouds | Weakly supervised segmentation, multi-label classification | - | Y (seasons, years) | - | `algal_bloom` **proxy** = Sargassum classes | Sargassum is macroalgae, not a bloom in general: wording in paper |
| baumgardner2015indianpines | 2015, Purdue PURR (dataset) | AVIRIS 220 bands, Indian Pine test site 3, June 1992 | (data release) | - | - | - | HS encoder pre-training (land cover) | We use the 200-band corrected cube (common practice; cite source of the corrected version) |
| grana_salinas | n.d., UPV/EHU dataset page | AVIRIS 224 bands, Salinas Valley CA, 512 x 217 px, 16 classes | (data release) | - | - | - | HS encoder pre-training (land cover) | No paper or DOI; cited as the page that credits the collectors. Acquisition year differs between sources: not stated |
| fuchs2023hyspecnet | 2023, IGARSS (DOI via arXiv) | Hyperspectral, 11,483 non-overlapping patches 128x128, 224 bands, 30 m GSD | Learned HS compression benchmark; "any unsupervised task" | - | - | - | Candidate HS pre-training set (gated; manual) | Licence conflict noted in DATASETS.md |
| hu2023mdas | 2023, ESSD | SAR, multispectral, hyperspectral, DSM, GIS; Augsburg, all on 7 May 2018 | Baselines for resolution enhancement, spectral unmixing, land cover | - | - | Y | Co-registered HS+MS of one place and date do exist, but without incident labels (H6 gap) | Land-cover label classes |
| drusch2012sentinel2 | 2012, Remote Sensing of Environment | Sentinel-2 mission (metadata only) | Mission description | - | - | - | MS sensor reference | - |

## Remote-sensing representation learning and fusion
| Key | Year, venue | Data / modality | Method | Unc | Time | Multi | Relation to SentinelFusion | Check |
|---|---|---|---|---|---|---|---|---|
| hong2022spectralformer | 2022, IEEE TGRS | Hyperspectral (metadata only) | Transformer for HS classification (title) | - | - | - | Spectral-sequence transformer; our encoder pools over bands instead | Architecture details |
| cong2022satmae | 2022, arXiv (NeurIPS 2022) | Temporal or multispectral satellite imagery | MAE pre-training; temporal embedding; band groups with spectral positional encodings | - | Y | - | Masked pre-training like our band masking; band groups vs our band-count-agnostic pooling | Whether it handles different band counts |
| tseng2023presto | 2023, arXiv | Pixel time series from many complementary sensors | Small self-supervised RS transformer | - | Y | Y | Closest in spirit (time + sensors); pixel-level, no incident heads or UQ in abstract | Its timestamp handling vs our decay bias |
| jakubik2023prithvi | 2023, arXiv | >1 TB HLS multispectral | Transformer foundation model, fine-tuned for flood mapping, wildfire scar segmentation, gap imputation, crops | - | Y (multi-temporal) | - | Same incident tasks (flood, burn scars) from MS only; strong baseline candidate | Fine-tuning protocol; licence of weights |
| li2022mmfusionreview | 2022, JAG | Multimodal RS (metadata only) | Review of deep multimodal RS fusion | - | - | Y | Survey for fusion background | Taxonomy to position our late token fusion |

## Architecture
| Key | Year, venue | Method | Relation | Check |
|---|---|---|---|---|
| vaswani2017attention | 2017, arXiv (NeurIPS) | Transformer, attention only | Fusion backbone | - |
| dosovitskiy2021vit | 2020, arXiv (ICLR 2021) | Transformer on image patches | Patch tokens in the HS/MS encoder | - |
| press2022alibi | 2021, arXiv (ICLR 2022) | Attention bias proportional to token distance (ALiBi); recency bias | Our decay bias -softplus(lambda_m) |t_i - t_j| is the same form over **time**, with a learned rate per modality | Cite as the origin of distance-proportional attention biases |
| he2016resnet | 2015, arXiv (CVPR 2016) | Residual networks | RGB encoder class (untrained in v0.1) | - |
| reimers2019sbert | 2019, arXiv (EMNLP) | Siamese BERT sentence embeddings | Frozen text encoder option (untrained head in v0.1) | - |

## Uncertainty, calibration, ordinal output
| Key | Year, venue | Claim in abstract | Used for | Check |
|---|---|---|---|---|
| gal2016dropout | 2015, arXiv (ICML 2016) | Dropout training as approximate Bayesian inference; uncertainty from dropout at test time | MC dropout, T = 20 | - |
| kendall2017uncertainties | 2017, arXiv (NeurIPS) | Aleatoric = observation noise, epistemic = explained away with data; combined framework; loss as learned attenuation | Heteroscedastic head + epistemic split; UI wording "data is ambiguous" vs "model doesn't know" | Our classification variant of the loss |
| depeweg2018decomposition | 2017, arXiv (ICML 2018) | Decomposing uncertainty into epistemic and aleatoric parts for decisions | Mutual-information split of predictive entropy | Exact entropy formulas |
| lakshminarayanan2017ensembles | 2016, arXiv (NeurIPS 2017) | Deep ensembles: simple, parallel, well calibrated, robust to shift | Alternative to MC dropout (discussion / limitation) | - |
| gawlikowski2023survey | 2021, arXiv | Survey of UQ in neural networks; reducible model vs irreducible data uncertainty | Background | Published version |
| guo2017calibration | 2017, arXiv (ICML) | Modern networks are poorly calibrated; temperature scaling is effective | Temperature fitted on val (H3) | - |
| naeini2014binary | 2014, arXiv | Binary classifier calibration, non-parametric; Sec. 2.1 defines ECE (bins, gap weighted by bin share) and MCE | Source cited for the ECE definition; we use the top-label multi-class form, 15 equal-width bins (ai/heads.py) | Checked in full text (arXiv/ar5iv) 2026-12-13 |
| naeini2015ece | 2015, AAAI | Bayesian Binning into Quantiles calibration (binary) | Cited for Bayesian binning only (not for ECE) | Full text behind bot checks (PMC, AAAI); title-level claim only |
| cao2020coral | 2019, arXiv (PRL 2020) | CORAL: rank-consistent ordinal regression, architecture-agnostic | Severity head (CORAL) | Note: severity labels absent in public data, so the head is untrained on real data |

## Evaluation and crisis informatics
| Key | Year, venue | Claim in abstract | Used for | Check |
|---|---|---|---|---|
| roberts2017blockcv | 2017, Ecography | Random CV on structured (spatial/temporal) data underestimates error; block CV addresses it | Spatially blocked splits + leakage guard | - |
| alam2018crisismmd | 2018, arXiv (ICWSM) | Multimodal (text + image) Twitter dataset from natural disasters | Text / RGB modality background; future TXT training data | Licence / Twitter terms |

## Gap statement (within these seed papers)
Among the seed papers, the abstracts show:
- incident datasets that are **single-sensor** or a fixed sensor pair (Sen1Floods11,
  Sen2Fire, CaBuAr, MARIDA);
- representation models that use **time and several sensors** (SatMAE, Presto, Prithvi)
  but report no **decomposed, calibrated uncertainty**;
- uncertainty and calibration methods (Gal, Kendall, Depeweg, Guo) developed **outside
  remote-sensing incident detection**.

None of the abstracts combines multi-sensor incident detection, per-observation age
weighting, and decomposed calibrated uncertainty in one served system. That is the claim
Paper 1 can make. It is only "within these seed papers"; widen the search before
claiming novelty. It must also respect EXPERIMENTS.md: the fusion and age-weighting
*mechanisms* exist, but their *benefit* is not measurable on the public data (H6, H7).
