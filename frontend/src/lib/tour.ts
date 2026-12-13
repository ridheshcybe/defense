/** The eight stages of the system, for the "How it works" tour (same as Figure 1 of Paper 1). */
export type StageStatus = 'working' | 'waiting' | 'partial'

export interface Stage {
  n: number
  title: string
  short: string
  plain: string
  details: string[]
  where: string
  status: StageStatus
  statusNote: string
}

export const STATUS_LABEL: Record<StageStatus, string> = {
  working: 'Working now',
  partial: 'Partly working',
  waiting: 'Code ready, training pending',
}

export const STAGES: Stage[] = [
  {
    n: 1, title: 'Public data', short: 'Satellite images, cameras, news',
    plain: 'The system learns from openly licensed satellite datasets: hyperspectral images (hundreds of colour bands) and Sentinel-2 multispectral images (13 bands). Flood, wildfire and floating-algae examples come with labels drawn by experts.',
    details: [
      'Datasets: Sen1Floods11 (floods), Sen2Fire and CaBuAr (wildfires), MARIDA (sargassum algae), Indian Pines and Salinas (hyperspectral land cover).',
      'Downloads are checksummed and never modified afterwards. Every licence is recorded.',
      'Camera, video and news collectors exist, but no public data labels incidents for them yet.',
    ],
    where: 'pipeline/datasets.py · docs/DATASETS.md', status: 'working',
    statusNote: 'Download scripts work; the large downloads run on Google Drive.',
  },
  {
    n: 2, title: 'Preprocessing', short: 'Tiles, quality checks, fair splits',
    plain: 'Large images are cut into tiles, checked for clouds and broken bands, and split into training and test sets by area, so the test never contains a neighbour of a training tile.',
    details: [
      'Official dataset splits are kept where they exist.',
      'Normalisation statistics come from the training split only.',
      'Tested on real Sen1Floods11 images.',
    ],
    where: 'pipeline/preprocess.py · pipeline/prepare.py', status: 'working',
    statusNote: 'Runs locally and as a Colab job.',
  },
  {
    n: 3, title: 'Encoder', short: 'One model for any number of bands',
    plain: 'Each image tile becomes a compact summary (256 numbers). One encoder reads both 13-band and 200-band images, because it first squeezes any number of colour bands into a fixed 16.',
    details: [
      'Pre-trained to map land cover and to fill in deliberately hidden colour bands.',
      'Encoders for camera, video and text are built but not trained.',
    ],
    where: 'ai/encoders.py · ai/train.py', status: 'waiting',
    statusNote: 'Training needs a GPU: Colab job T37.',
  },
  {
    n: 4, title: 'Fusion', short: 'Weighs all observations, fresh ones more',
    plain: 'All observations of an area are read together. Each source has a learned "staleness" rate: an hour-old webcam frame can count more than a satellite image from last week.',
    details: [
      'A transformer over one token per observation (summary + source + age).',
      'The attention between two observations shrinks with the time between them, at a rate learned per source.',
    ],
    where: 'ai/fusion.py · ai/train_fusion.py', status: 'waiting',
    statusNote: 'Training needs a GPU: Colab job T38.',
  },
  {
    n: 5, title: 'Decision', short: 'Incident type, severity, noise level',
    plain: 'From the combined view the model gives a probability for each incident type, a severity from 0 to 4, and an estimate of how noisy the data is.',
    details: [
      'Seven types: none, wildfire, flood, oil spill, algal bloom, industrial plume, landslide.',
      'No public data grades severity, so severity uses a published rule (confidence and uncertainty).',
    ],
    where: 'ai/heads.py', status: 'waiting', statusNote: 'Trained together with fusion (T38).',
  },
  {
    n: 6, title: 'Uncertainty', short: 'How sure, and why not',
    plain: 'The decision is repeated 20 times with small random changes. Disagreement means "the model does not know"; agreement on a mixed answer means "the data is ambiguous". Confidence is calibrated so 80% means right about 80% of the time.',
    details: [
      'MC dropout (20 passes) with entropy split into epistemic and aleatoric parts.',
      'Temperature scaling fitted on validation data.',
    ],
    where: 'ai/heads.py · ai/evaluate.py', status: 'working',
    statusNote: 'Runs in every prediction (in this demo: on the synthetic demo model).',
  },
  {
    n: 7, title: 'Alert', short: 'Recorded and pushed live',
    plain: 'If an incident is at least 50% likely, it is recorded with its evidence and pushed instantly to everyone watching that area.',
    details: [
      'Live updates over WebSocket; responders only receive their own areas.',
      'Identical requests within 5 minutes do not create duplicate incidents.',
    ],
    where: 'api/main.py · api/realtime.py', status: 'working', statusNote: 'Working now.',
  },
  {
    n: 8, title: 'Served system', short: 'Checked model, four role views',
    plain: 'Only a registered model whose files match their recorded fingerprints is served. If it cannot use a request, a clearly labelled placeholder answers. Analysts, responders, decision makers and admins each get their own view.',
    details: [
      'Speed on an ordinary CPU: under 0.31 s at p95 for the heaviest request (8 image tiles).',
      'PDF briefs for decision makers; every screen says which model answered.',
    ],
    where: 'api/real_predictor.py · ai/registry.py · frontend/', status: 'working', statusNote: 'Working now.',
  },
]
