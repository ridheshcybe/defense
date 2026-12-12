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
