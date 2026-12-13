"""Phase 7: Paper 1 citations, tables from results only, bibliography generation."""
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
RESEARCH = ROOT / "docs" / "research"
sys.path.insert(0, str(ROOT / "scripts"))

import fetch_refs  # noqa: E402
import paper_tables  # noqa: E402

MAIN = (RESEARCH / "paper1" / "main.tex").read_text(encoding="utf-8")


def cited() -> set[str]:
    return {k.strip() for group in re.findall(r"\\cite[tp]?\{([^}]*)\}", MAIN) for k in group.split(",")}


def test_every_citation_is_a_verified_seed():
    bib = set(re.findall(r"^@\w+\{([^,]+),", (RESEARCH / "references.bib").read_text(encoding="utf-8"), re.M))
    seeds = {p["key"] for p in yaml.safe_load((RESEARCH / "seeds.yaml").read_text(encoding="utf-8"))["papers"]}
    fetched = set(json.loads((RESEARCH / "seeds.json").read_text(encoding="utf-8")))
    keys = cited()
    assert len(keys) >= 20
    assert keys <= bib and keys <= seeds and keys <= fetched, keys - (bib & seeds & fetched)


def test_tables_and_macros_are_inputs_of_main():
    out = paper_tables.build(ROOT / "nonexistent", log=lambda *_: None)
    for name in out:
        assert f"\\input{{tables/{name}}}" in MAIN
    used = set(re.findall(r"\\(res[A-Za-z]+)", MAIN))
    defined = set(re.findall(r"\\newcommand\{\\(res[A-Za-z]+)\}", out["results_macros"]))
    assert used <= defined, used - defined


def test_missing_results_stay_data():
    out = paper_tables.build(ROOT / "nonexistent", log=lambda *_: None)
    for name, tex in out.items():
        if name in ("results_macros", "tab_latency"):         # latency results exist in the repo
            continue
        body = re.sub(r"\\caption\{.*?\}\n", "", tex)          # captions may mention thresholds
        assert re.search(r"\d\.\d", body) is None, name         # no number without a results file
    assert out["tab_detection"].count(paper_tables.D) == 15


def _write(d: Path, name: str, data: dict):
    (d / name).write_text(json.dumps(data), encoding="utf-8")


def test_real_results_fill_and_smoke_or_synthetic_are_refused(tmp_path):
    m = {"macro_f1": 0.71, "accuracy": 0.8, "roc_auc_ovr": 0.9, "ece_15": 0.04, "nll": 0.5, "brier": 0.3, "n": 120,
         "per_class": {"flood": {"f1": 0.66, "roc_auc": 0.88, "support": 30}},
         "uncalibrated": {"ece_15": 0.09, "nll": 0.6, "brier": 0.32, "macro_f1": 0.71},
         "baselines": {"majority": {"macro_f1": 0.2, "accuracy": 0.5, "roc_auc_ovr": 0.5, "ece_15": 0.5, "nll": 9.0},
                       "class_prior": {"macro_f1": 0.2, "accuracy": 0.5, "roc_auc_ovr": 0.5, "ece_15": 0.0, "nll": 1.2}},
         "uncertainty": {"total": {"mean_correct": 0.2, "mean_wrong": 0.6, "error_auroc": 0.77}}}
    _write(tmp_path, "fusion_eval_metrics.json", {"metrics": m, "temperature": 1.37, "synthetic": False,
                                                  "ablations": {"without_MS": {"macro_f1": 0.3, "delta_macro_f1": -0.41,
                                                                               "ece_15": 0.2}}})
    out = paper_tables.build(tmp_path, log=lambda *_: None)
    assert "0.710" in out["tab_detection"] and "0.200" in out["tab_detection"]
    assert "-0.410" in out["tab_ablation"] and "1.37" in out["tab_calibration"]
    assert "\\newcommand{\\resErrAuroc}{0.770}" in out["results_macros"]
    assert paper_tables.D in out["tab_encoder"]                       # encoder file absent

    logs = []
    _write(tmp_path, "fusion_eval_metrics.json", {"metrics": m, "synthetic": True})
    out = paper_tables.build(tmp_path, log=logs.append)
    assert "0.710" not in out["tab_detection"] and any("REFUSED" in s for s in logs)

    smoke = tmp_path / "smoke"
    smoke.mkdir()
    _write(smoke, "train_encoder_metrics.json", {"smoke": True, "test": {"marida": {"miou": 0.5}}})
    assert "0.500" not in paper_tables.build(smoke, log=lambda *_: None)["tab_encoder"]


def test_latency_table_comes_from_committed_results():
    out = paper_tables.build(ROOT / "results", log=lambda *_: None)
    lat = json.loads((ROOT / "results" / "latency_api.json").read_text())
    p95 = lat["scenarios"]["real_tiles_8"]["request_ms"]["p95"]
    assert f"{p95:.1f}" in out["tab_latency"] and "random weights" in out["tab_latency"]


def test_bibtex_keeps_case_and_escapes():
    m = {"title": "SatMAE & <i>Sen2</i>: 50% band_groups", "authors": [("Hernández", "José")], "year": 2022,
         "venue": "J", "type": "journal-article", "doi": "10.1/x_y", "volume": "1", "pages": "1-2"}
    b = fetch_refs.bibtex("k", {}, m)
    assert "title = {{SatMAE \\& Sen2: 50\\% band\\_groups}}" in b
    assert "doi = {10.1/x_y}" in b and b.startswith("@article{k,")


def test_manual_seed_needs_no_network_and_keeps_url(tmp_path, monkeypatch):
    seeds = tmp_path / "seeds.yaml"
    seeds.write_text(yaml.safe_dump({"papers": [{
        "key": "page2026", "expect_title": "Scenes", "confirmed": False,
        "manual": {"title": "Remote Sensing Scenes", "authors": [["Doe", "Jane"]],
                   "howpublished": "Lab page", "url": "https://example.org/scenes"}}]}), encoding="utf-8")
    monkeypatch.setattr(fetch_refs, "RESEARCH", tmp_path)
    monkeypatch.setattr(fetch_refs, "get", lambda url: (_ for _ in ()).throw(AssertionError("network used")))
    assert fetch_refs.main(["--seeds", str(seeds)]) == 0
    bib = (tmp_path / "references.bib").read_text(encoding="utf-8")
    assert "@misc{page2026," in bib and "url = {https://example.org/scenes}" in bib and "year = {n.d.}" in bib
