# Live demo (prototype for showing people) — T90

Shows the whole running system in a few minutes: data → model → uncertainty → alert → the
four role views. Runs on a laptop CPU; no GPU, no downloads.

## Start
```powershell
powershell -ExecutionPolicy Bypass -File scripts\demo.ps1
```
First run trains the demo model (about a minute, `python -m api.demo prepare`, output in
`data/demo/`, git-ignored). It then opens the API (:8000, demo model) and the web app (:5173)
in two windows and the browser. `-Rebuild` retrains. Close the two windows to stop.
Manual: `.venv\Scripts\python -m api.demo env --powershell` prints the environment for
`uvicorn api.main:app`; the `api-demo` entry in `.claude/launch.json` does the same.

## Script (5 minutes)
1. Sign in as `analyst` (password: `DEMO_PASSWORD` in api/store.py). Open a second window
   signed in as `responder` (or `manager`) beside it.
2. Click **How it works**: walk the eight stages (same as Figure 1 of Paper 1). Green = working
   now, orange = code ready, GPU training pending (encoder, fusion, decision).
3. **Play all scenarios**. Each one is a real request through API → model → 20-pass
   uncertainty → alert rule → WebSocket push:

   | Scenario | What it shows | Typical result |
   |---|---|---|
   | Flood, two fresh satellite passes | fresh evidence → confident alert | flood ~96%, Confident, alert |
   | Algal bloom, hyperspectral scene | evidence panel: HS carried the decision | algal bloom ~96%, Confident, alert |
   | Wildfire, satellites agree | weaker signal → alert with a warning | wildfire ~60–67%, uncertainty warning, alert |
   | Same flood signal, 3 weeks old | learned staleness: old evidence alone is distrusted | ~17%, Highly uncertain, no alert |
   | Only camera, video, news | no reliable signal → no alert | ~17%, Highly uncertain, no alert |

4. In the responder window, alerts for their areas appear live (the Pune wildfire does not:
   it is not their area).
5. **Reset demo data** restores the seeded incidents.

## Honesty rules
- The demo model (`fusion-demo`, v1) is trained on **synthetic** events (`ai.synthetic` plus a
  share of stale-only events, `api.demo.demo_events`). The registry marks it `synthetic`; the
  UI shows the red "synthetic data" badge; it is a `candidate`, never `production`. Its answers
  are not detections and never go into Paper 1.
- Scenario stories state only behaviour that `tests/test_demo.py` checks.

## Shareable page
`docs/showcase/index.html` (+ `img/`, screenshots from this demo, 2026-12-13): a one-page
system tour for people who will not run the code. Published as a private Claude artifact
("SentinelFusion system tour"); the owner shares it from its page on claude.ai. Update the
numbers in it by hand when real results exist.
