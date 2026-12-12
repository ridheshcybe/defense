"""Paper 1 tables from results/*.json only (T89).

Writes docs/research/paper1/tables/*.tex and results_macros.tex. A value is printed only if
it is in a real results file; anything missing is \\DATA (rendered "[DATA]"). Files that
are smoke runs or marked synthetic are refused (CLAUDE.md data rules), so a pipeline check
can never reach the paper.

    python scripts/paper_tables.py                 # after copying Colab results into results/
    python scripts/paper_tables.py --results other/results --out /tmp/tables
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = {
    "encoder": "train_encoder_metrics.json",   # T37
    "eval": "fusion_eval_metrics.json",        # T39
    "latency": "latency_api.json",             # T67 (16 threads)
    "latency1": "latency_api_1thread.json",    # T67 (1 thread)
}
ENCODER_DATASETS = ["sen1floods11", "sen2fire", "marida", "indian_pines", "salinas"]
EVAL_CLASSES = ["none", "flood", "wildfire", "algal_bloom"]          # classes with real labels
DATASET_LABEL = {"sen1floods11": "Sen1Floods11", "sen2fire": "Sen2Fire", "marida": "MARIDA",
                 "indian_pines": "Indian Pines", "salinas": "Salinas"}
CLASS_LABEL = {"none": "none", "flood": "flood", "wildfire": "wildfire", "algal_bloom": "sargassum (algal-bloom proxy)"}
D = r"\DATA{}"


def load(results: Path, kind: str, log=print) -> dict | None:
    p = results / FILES[kind]
    if not p.exists():
        log(f"missing {p.name}: cells stay [DATA]")
        return None
    data = json.loads(p.read_text(encoding="utf-8"))
    if "smoke" in p.name or data.get("smoke") or data.get("synthetic"):
        log(f"REFUSED {p.name}: smoke/synthetic results never fill paper tables")
        return None
    return data


def dig(d: dict | None, *keys):
    for k in keys:
        if not isinstance(d, dict) or d.get(k) is None:
            return None
        d = d[k]
    return d


def f(v, digits: int = 3, signed: bool = False) -> str:
    if v is None:
        return D
    if isinstance(v, int) and not isinstance(v, bool):
        return str(v)
    return f"{v:+.{digits}f}" if signed else f"{v:.{digits}f}"


def table(caption: str, label: str, cols: str, header: list[str], rows: list[list[str]], note: str = "") -> str:
    body = "\n".join("  " + " & ".join(r) + r" \\" for r in rows)
    note = f"\n  \\\\[2pt]\\footnotesize {note}" if note else ""
    return (f"\\begin{{table}}[t]\n\\centering\n\\caption{{{caption}}}\n\\label{{{label}}}\n"
            f"\\begin{{tabular}}{{{cols}}}\n\\toprule\n  {' & '.join(header)} \\\\\n\\midrule\n{body}\n"
            f"\\bottomrule\n\\end{{tabular}}{note}\n\\end{{table}}\n")


def build(results: Path, log=print) -> dict[str, str]:
    enc, ev, lat, lat1 = (load(results, k, log) for k in FILES)
    m = dig(ev, "metrics")
    out = {}

    rows = [[DATASET_LABEL[ds], f(dig(enc, "test", ds, "tiles")), f(dig(enc, "test", ds, "pixel_acc")),
             f(dig(enc, "test", ds, "miou")), f(dig(enc, "test", ds, "majority_miou"))] for ds in ENCODER_DATASETS]
    out["tab_encoder"] = table("Encoder pre-training, test split (H1). Majority: predict the most frequent class.",
                               "tab:encoder", "lrrrr", ["Dataset", "Tiles", "Pixel acc.", "mIoU", "Majority mIoU"], rows)

    keys = ["macro_f1", "accuracy", "roc_auc_ovr", "ece_15", "nll"]
    rows = [["SentinelFusion"] + [f(dig(m, k)) for k in keys]]
    for b, name in (("majority", "Majority class"), ("class_prior", "Class prior")):
        rows.append([name] + [f(dig(m, "baselines", b, k)) for k in keys])
    out["tab_detection"] = table(
        "Incident detection on held-out test events (H2). Baseline priors come from the validation split.",
        "tab:detection", "lrrrrr", ["Model", "Macro-F1", "Acc.", "ROC-AUC", "ECE", "NLL"], rows)

    rows = [[CLASS_LABEL[c], f(dig(m, "per_class", c, "support")), f(dig(m, "per_class", c, "f1")),
             f(dig(m, "per_class", c, "roc_auc"))] for c in EVAL_CLASSES]
    out["tab_per_class"] = table("Per-class results (H2). Oil spill, industrial plume and landslide have no public labels and are not evaluated.",
                                 "tab:perclass", "lrrr", ["Class", "Support", "F1", "ROC-AUC"], rows)

    rows = [[name] + [f(dig(src, k)) for k in ("ece_15", "nll", "brier", "macro_f1")]
            for name, src in (("Uncalibrated ($T=1$)", dig(m, "uncalibrated")), ("Temperature-scaled", m))]
    out["tab_calibration"] = table(f"Calibration before and after temperature scaling (H3), fitted $T = {f(dig(ev, 'temperature'), 2)}$.",
                                   "tab:calibration", "lrrrr", ["", "ECE (15 bins)", "NLL", "Brier", "Macro-F1"], rows)

    rows = [[k.capitalize(), f(dig(m, "uncertainty", k, "mean_correct")), f(dig(m, "uncertainty", k, "mean_wrong")),
             f(dig(m, "uncertainty", k, "error_auroc"))] for k in ("epistemic", "aleatoric", "total")]
    out["tab_uncertainty"] = table("Does uncertainty flag errors? (H4) Mean on correct and wrong test predictions; error-AUROC 0.5 = no signal.",
                                   "tab:uncertainty", "lrrr", ["Uncertainty", "Mean (correct)", "Mean (wrong)", "Error-AUROC"], rows)

    abl = dig(ev, "ablations") or {}
    names = sorted(k for k in abl if k.startswith("without_")) or ["without_MS", "without_HS"]
    names += ["decay_off"]
    rows = [[n.replace("without_", "without ").replace("decay_off", "temporal decay off"),
             f(dig(abl, n, "macro_f1")), f(dig(abl, n, "delta_macro_f1"), signed=True), f(dig(abl, n, "ece_15"))]
            for n in names]
    out["tab_ablation"] = table(
        "Test-time ablations (H5, H7 check). Real events are single-modality, so removing a modality removes all evidence of those events; ages are 0, so decay off must give $\\Delta = 0$.",
        "tab:ablation", "lrrr", ["Setting", "Macro-F1", "$\\Delta$ Macro-F1", "ECE"], rows)

    scen = [("mock_3obs", "Placeholder, 3 obs."), ("real_features_8", "8 precomputed embeddings"),
            ("real_ms_tile_1", "1 MS tile ($13{\\times}128{\\times}128$)"), ("real_hs_tile_1", "1 HS tile ($200{\\times}16{\\times}16$)"),
            ("real_tiles_8", "8 tiles (4 MS + 4 HS)"), ("fallback_text", "Text only (fallback)")]
    rows = [[lab] + [f(dig(src, "scenarios", k, "request_ms", q), 1) for src in (lat, lat1) for q in ("p50", "p95")]
            for k, lab in scen]
    w = dig(lat, "weights")
    note = ("Production architecture with random weights: latency only." if w == "untrained" else "")
    out["tab_latency"] = table("Request latency through the API on CPU, ms, 20 MC-dropout passes (H8). Target p95 $<$ 1500 ms.",
                               "tab:latency", "lrrrr", ["Request", "p50 (16 thr.)", "p95 (16 thr.)", "p50 (1 thr.)", "p95 (1 thr.)"],
                               rows, note)

    macros = {
        "resMacroFOne": f(dig(m, "macro_f1")), "resRocAuc": f(dig(m, "roc_auc_ovr")),
        "resEce": f(dig(m, "ece_15")), "resEceUncal": f(dig(m, "uncalibrated", "ece_15")),
        "resErrAuroc": f(dig(m, "uncertainty", "total", "error_auroc")), "resTemperature": f(dig(ev, "temperature"), 2),
        "resTestEvents": f(dig(m, "n")), "resWorstLatencyPNinetyFive": f(dig(lat, "scenarios", "real_tiles_8", "request_ms", "p95"), 0),
        "resWorstLatencyOneThread": f(dig(lat1, "scenarios", "real_tiles_8", "request_ms", "p95"), 0),
    }
    out["results_macros"] = "% Generated by scripts/paper_tables.py. Do not edit.\n" + "".join(
        f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in macros.items())
    return out


def main(argv: list[str] | None = None) -> dict[str, str]:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--results", default=str(ROOT / "results"))
    ap.add_argument("--out", default=str(ROOT / "docs/research/paper1/tables"))
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    out = build(Path(a.results))
    o = Path(a.out)
    o.mkdir(parents=True, exist_ok=True)
    for name, tex in out.items():
        (o / f"{name}.tex").write_text(tex, encoding="utf-8")
    n_data = sum(t.count(D) for t in out.values())
    print(f"wrote {len(out)} files to {o}; {n_data} cells still [DATA]")
    return out


if __name__ == "__main__":
    main()
