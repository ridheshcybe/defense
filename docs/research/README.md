# Paper 1 research folder (Phase 7)

| File | What | Made by |
|---|---|---|
| `seeds.yaml` | Seed papers: DOI / arXiv id, why cited, `confirmed` flag | edited by hand |
| `seeds.json` | Fetched metadata + abstracts (Crossref / DataCite / arXiv) | `python scripts/fetch_refs.py` |
| `references.bib` | Bibliography, generated from `seeds.json` only | `python scripts/fetch_refs.py` (`--offline` to rebuild without network) |
| `literature_matrix.md` | One row per seed, filled from abstracts only | by hand from `seeds.json` |
| `paper1/main.tex` | Paper 1 draft, `[DATA]` where results are missing | by hand |
| `paper1/tables/*.tex` | Result tables + `results_macros.tex` | `python scripts/paper_tables.py` (results/*.json only) |

## Status
- Seed papers are **candidates**: confirm or remove each in `seeds.yaml`, add your own by
  DOI / arXiv id, then run `python scripts/fetch_refs.py`. Related Work cites seeds only.
- Results: all `[DATA]` except latency (T67). After the Colab chain, copy the results into
  `results/` and run `python scripts/paper_tables.py`. Smoke / synthetic files are refused.
- Open checks are marked `[TODO: ...]` in blue in the PDF.

## Build the PDF
```
cd docs/research/paper1
pdflatex main && bibtex main && pdflatex main && pdflatex main
```
MiKTeX on this machine: `latexmk` refuses to run until MiKTeX has checked for updates
(MiKTeX Console > Updates), and package lookup fails on a PATH entry that points at
`nvidia-smi.exe` (a file, not a folder). Running pdflatex with a PATH that lacks that entry works.
