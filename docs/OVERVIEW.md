# SentinelFusion in plain language

_For readers who are not engineers. Technical details: `SENTINELFUSION_SPEC.md`._

## What it is for
SentinelFusion watches places you care about (an "area of interest", such as a lake, a
river valley or an industrial site) and warns you when something may be going wrong there:
a wildfire, a flood, an oil spill, an algal bloom, an industrial plume or a landslide.

It does not only say *what* it thinks is happening. It also says **how sure it is**, and
why. A warning you cannot judge is not much use in an emergency.

## Where the information comes from
It combines five kinds of observation, because each sees something the others miss:

| Source | What it is | Good at | Weak at |
|---|---|---|---|
| Hyperspectral (HS) | Satellite images with 100-300 colour bands | Telling materials apart (oil vs water, algae, smoke) | Rare: a pass every few days or weeks |
| Multispectral (MS) | Satellite images with about 13 bands (Sentinel-2) | Regular wide coverage, water and burn mapping | Clouds block it; about every 5 days |
| Camera stills (RGB) | Public webcams, drone photos | Up-to-the-minute, easy to check by eye | Only sees one spot; night and weather |
| Video (VID) | Short webcam clips | Movement: smoke, rising water | Same as cameras |
| News / text (TXT) | News reports | Early reports from people on site | Can be vague, late or wrong |

Only public, openly licensed data is used. The full list with licences is in `DATASETS.md`.

## How it decides, step by step
1. **Read each observation.** Each image, clip or text is turned into a compact summary
   (a list of numbers) by a model trained for that kind of data.
2. **Weigh them together.** A second model looks at all summaries for the area at once.
   Older observations count less than fresh ones, and it learns by how much for each source
   (a satellite image from last week matters less than a webcam frame from an hour ago).
3. **Decide.** It gives a probability for each incident type, a severity from 0 (none) to
   4 (critical), and how much each source contributed ("evidence").
4. **Say how sure it is.** It runs the decision 20 times with small random changes. If the
   answers disagree, the model itself is unsure ("the model doesn't know"). If they agree
   but the evidence is mixed, the data is ambiguous ("the data is unclear"). Both are shown.
5. **Record and alert.** If an incident is likely enough (50% or more), it is recorded
   and pushed to everyone watching that area.

## Who sees what
| Person | Their question | What their screen shows |
|---|---|---|
| Analyst | "Is this real, and why?" | Map, all incidents, full evidence, a tool to run new checks |
| Field responder | "Where do I go and what do I expect?" | Only their assigned areas, worst incident first |
| Decision maker | "What needs a decision now?" | Counts by severity, urgent list, a PDF brief to share |
| Administrator | "Is the system healthy?" | System status, which model is running, all areas |

Every screen shows which model answered. "Placeholder model" means no trained model is
running yet and the answers must not be acted on.

## How to read the confidence and uncertainty
- **Confident** (green): the sources agree. Still check before large decisions.
- **Some uncertainty** (amber): check the evidence before acting.
- **Highly uncertain** (red): verify on the ground or wait for more data.

More, fresher and more varied observations make the system surer. Some situations stay
uncertain whatever you add, because the data itself is ambiguous; the screen says which.

## What it can and cannot do today (honest status, December 2026)
- The whole system runs end to end: data download and preparation, training code, the
  website, alerts, PDF briefs. Training needs a GPU and runs on Google Colab; until those
  runs are done, the website answers with a **placeholder** and says so on every screen.
- Public satellite data with incident labels exists for **floods** (Sen1Floods11),
  **wildfires** (Sen2Fire, CaBuAr) and floating **sargassum algae** (MARIDA, used as a
  stand-in for algal blooms). No suitable public labels were found yet for oil spills
  (one candidate needs checking), industrial plumes or landslides, so the trained model
  cannot recognise those yet.
- No public data rates how *severe* an incident is, so severity is calculated by a fixed,
  published rule from confidence and uncertainty. It is not learned.
- The camera, video and news models are not trained yet. The trained model currently uses
  satellite images only and ignores the rest (the screen tells you when that happens).
- Speed: a check takes well under a second on an ordinary computer (`LATENCY.md`).

## Words used
| Word | Meaning |
|---|---|
| Area of interest (AOI) | A rectangle on the map that is watched |
| Incident | A recorded warning: type, severity, place, time, status |
| Confidence | How likely the top answer is, from 0% to 100% (checked against past data) |
| Epistemic uncertainty | The model doesn't know: it has seen too few similar cases |
| Aleatoric uncertainty | The data is ambiguous: more data of the same kind may not help |
| Evidence | How much each source contributed to the answer |
| Fallback | The trained model could not use the input, so the placeholder answered |
| Model registry | The list of trained models, with checks that the files were not altered |
