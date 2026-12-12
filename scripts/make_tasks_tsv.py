"""One-off generator for docs/SENTINELFUSION_TASKS.tsv (v0.1 regeneration).

After generation the TSV is edited directly; do not re-run unless rebuilding from scratch.
"""
import csv
import sys
from pathlib import Path

H = ["ID", "Phase", "Task", "Owner", "Status", "%Complete", "DependsOn", "Notes"]
D = "Done"
T = "Todo"
rows = [
    # Phase 1 Foundation
    ("T80", "1 Foundation", "git init, .gitignore (**/._*), .gitattributes", "agent", D, 100, "", "commit cad8368"),
    ("T82", "1 Foundation", "vitest exclude **/._* (verified with decoy file)", "agent", D, 100, "T80", "frontend/vite.config.ts"),
    ("T83", "1 Foundation", "CI: GitHub Actions backend pytest + frontend typecheck/test/build", "agent", D, 100, "T80", "runs once a GitHub remote is pushed (user)"),
    ("T81", "1 Foundation", "docs/ skeleton, results/, notebooks/, configs/", "agent", D, 100, "T80", ""),
    ("T79", "1 Foundation", "Kanban export docs/KANBAN.md (board created by user)", "agent", T, 0, "T74", ""),
    # Phase 2 Bootstrap docs
    ("T72", "2 Docs", "SENTINELFUSION_SPEC.md v0.1", "agent", D, 100, "", "written from scratch"),
    ("T73", "2 Docs", "API_CONTRACT.md v0.1", "agent", D, 100, "T72", ""),
    ("T74", "2 Docs", "Regenerate SENTINELFUSION_TASKS.tsv", "agent", D, 100, "T72", "scripts/make_tasks_tsv.py"),
    ("T75", "2 Docs", "Plain-language overview docs/OVERVIEW.md", "agent", T, 0, "T72", ""),
    ("T77", "2 Docs", "Query->SQL mappings docs/QUERY_SQL_MAPPINGS.md", "agent", T, 0, "T78", ""),
    ("T78", "2 Docs", "Ontology->warehouse mapping docs/ONTOLOGY_WAREHOUSE.md", "agent", T, 0, "T72", ""),
    ("T76", "2 Docs", "Experiment/hypothesis table docs/EXPERIMENTS.md (merges T47)", "agent", T, 0, "T72", ""),
    ("T71", "2 Docs", "Dataset register docs/DATASETS.md (licence, access, size)", "agent", T, 0, "T72", ""),
    # Phase 3 Backend
    ("T01", "3 Backend", "Schemas + in-memory repository + seed data (AOIs, incidents, demo users)", "agent", T, 0, "T73", ""),
    ("T02", "3 Backend", "Auth (login, HMAC token) + RBAC dependency", "agent", T, 0, "T01", ""),
    ("T03", "3 Backend", "AOI + incident routes", "agent", T, 0, "T02", ""),
    ("T04", "3 Backend", "Mock /api/inference/predict per contract", "agent", T, 0, "T02", ""),
    ("T05", "3 Backend", "Error envelope, logging, rate limiting, caching, model fallback", "agent", T, 0, "T03", ""),
    ("T06", "3 Backend", "WebSocket /ws/incidents", "agent", T, 0, "T03", ""),
    # Phase 3 Frontend
    ("T10", "3 Frontend", "API client + types matching contract", "agent", T, 0, "T73", ""),
    ("T11", "3 Frontend", "Login + auth context + RBAC routing", "agent", T, 0, "T10", ""),
    ("T12", "3 Frontend", "Leaflet map component (AOIs, incidents)", "agent", T, 0, "T10", ""),
    ("T13", "3 Frontend", "Four role views (analyst, responder, decision maker, admin)", "agent", T, 0, "T11", ""),
    ("T68", "3 Frontend", "Confidence/uncertainty UI", "agent", T, 0, "T13", ""),
    ("T14", "3 Frontend", "Onboarding wizard", "agent", T, 0, "T13", ""),
    ("T15", "3 Frontend", "PDF export (decision brief)", "agent", T, 0, "T13", ""),
    ("T70", "3 Frontend", "WebSocket live updates", "agent", T, 0, "T06", ""),
    # Phase 4 Data
    ("T53", "4 Data", "Satellite collector (Sentinel-2 STAC, dry-run)", "agent", T, 0, "T01", ""),
    ("T54", "4 Data", "Webcam collector (dry-run)", "agent", T, 0, "T01", "real webcam URLs: user"),
    ("T55", "4 Data", "News collector (RSS, dry-run)", "agent", T, 0, "T01", ""),
    ("T56", "4 Data", "Data-quality rules", "agent", T, 0, "T53", ""),
    ("T57", "4 Data", "Collector manifest", "agent", T, 0, "T56", ""),
    ("T50", "4 Data", "Dataset download scripts (public only)", "agent", T, 0, "T71", "HySpecNet-11k gated: manual"),
    ("T51", "4 Data", "Preprocessing: tiling, normalisation, spatial splits, manifest.csv + CPU smoke test", "agent", T, 0, "T50", ""),
    ("T52", "4 Data", "Colab job: full preprocessing of HS/MS datasets", "colab", T, 0, "T51", ""),
    # Phase 5 AI
    ("T58", "5 AI", "Encoders HS/MS code + smoke test", "agent", T, 0, "T51", ""),
    ("T59", "5 AI", "Encoders RGB/VID/TXT code + smoke test", "agent", T, 0, "T51", ""),
    ("T60", "5 AI", "Fusion transformer with temporal decay + smoke test", "agent", T, 0, "T58", ""),
    ("T61", "5 AI", "Incident/severity/uncertainty heads + calibration", "agent", T, 0, "T60", ""),
    ("T62", "5 AI", "Evaluation: F1, ROC-AUC, ECE, latency, ablations", "agent", T, 0, "T61", ""),
    ("T63", "5 AI", "Model registry + versioning", "agent", T, 0, "T62", ""),
    ("T37", "5 AI", "Colab job: encoder pre-training", "colab", T, 0, "T58,T52", ""),
    ("T38", "5 AI", "Colab job: fusion + heads training", "colab", T, 0, "T37,T61", ""),
    ("T39", "5 AI", "Colab job: evaluation + ablations", "colab", T, 0, "T38,T62", ""),
    ("T40", "5 AI", "Verify Colab results copied into results/", "agent", T, 0, "T39", ""),
    # Phase 6 Integration
    ("T65", "6 Integration", "Real model behind /api/inference/predict (same contract)", "agent", T, 0, "T40", ""),
    ("T66", "6 Integration", "Wire 4 role views to live API end to end", "agent", T, 0, "T65", ""),
    ("T67", "6 Integration", "Latency check of live inference", "agent", T, 0, "T65", ""),
    # Phase 7 Paper
    ("T84", "7 Paper", "docs/research/ seed papers list", "agent", T, 0, "", "user supplies PDFs/BibTeX"),
    ("T85", "7 Paper", "Literature matrix", "agent", T, 0, "T84", ""),
    ("T86", "7 Paper", "Paper 1 main.tex skeleton with [DATA] placeholders", "agent", T, 0, "T76", ""),
    ("T88", "7 Paper", "Related Work draft (from seed papers only)", "agent", T, 0, "T85", ""),
    ("T89", "7 Paper", "Fill tables from results/*.json only", "agent", T, 0, "T40,T86", ""),
]

out = Path(sys.argv[1] if len(sys.argv) > 1 else "docs/SENTINELFUSION_TASKS.tsv")
with out.open("w", newline="", encoding="utf-8") as f:
    w = csv.writer(f, delimiter="\t", lineterminator="\n")
    w.writerow(H)
    w.writerows(rows)
print(f"wrote {len(rows)} tasks to {out}")
