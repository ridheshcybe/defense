"""T62 tests: metrics against hand-computed / scipy values, ablations, CLI smoke."""
import json

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from ai import evaluate as ev  # noqa: E402
from ai.model import FusionClassifier, save_batch  # noqa: E402
from ai.synthetic import make_events  # noqa: E402

pytestmark = pytest.mark.torch


def test_f1_hand_computed():
    y = np.array([0, 0, 1, 1, 2])
    p = np.array([0, 1, 1, 1, 0])
    macro, per = ev.f1_scores(p, y, 4)
    assert per[0] == pytest.approx(0.5) and per[1] == pytest.approx(0.8) and per[2] == 0.0
    assert per[3] is None                                     # absent class excluded
    assert macro == pytest.approx((0.5 + 0.8 + 0.0) / 3)


def test_auc_matches_mann_whitney_with_ties():
    from scipy.stats import mannwhitneyu
    rng = np.random.default_rng(0)
    s = rng.integers(0, 5, 200).astype(float)                 # many ties
    pos = rng.random(200) < 0.4
    u = mannwhitneyu(s[pos], s[~pos]).statistic
    assert ev.binary_auc(s, pos) == pytest.approx(u / (pos.sum() * (~pos).sum()))
    assert ev.binary_auc(s, np.ones(200, bool)) is None
    assert ev.binary_auc(np.array([0.1, 0.9]), np.array([False, True])) == 1.0


def test_classification_metrics_perfect():
    y = torch.tensor([0, 1, 2, 1])
    m = ev.classification_metrics(torch.eye(7)[y], y)
    assert m["accuracy"] == 1 and m["macro_f1"] == 1 and m["roc_auc_ovr"] == 1
    assert m["ece_15"] == pytest.approx(0) and m["brier"] == pytest.approx(0)
    assert m["per_class"]["flood"]["support"] == 1 and m["per_class"]["landslide"]["f1"] is None


def test_drop_modality_only_touches_mask():
    b = make_events(8, dim=8)
    d = ev.drop_modality(b, 0)
    assert not (d["mask"] & (b["modality"] == 0)).any()
    keep = b["modality"] != 0
    assert torch.equal(d["mask"][keep], b["mask"][keep]) and torch.equal(d["emb"], b["emb"])


@pytest.fixture(scope="module")
def trained():
    return ev.smoke_model()


def test_smoke_model_learns_and_ablations_make_sense(trained):
    model, val, test = trained
    t = ev.fit_temperature(ev.eval_logits(model, val), val["type"])
    r = ev.evaluate(model, test, t, passes=8, latency_runs=3)
    m = r["metrics"]
    assert m["macro_f1"] > 0.6 and m["roc_auc_ovr"] > 0.9          # chance is 1/7
    abl = r["ablations"]
    assert abl["without_HS"]["delta_macro_f1"] < -0.1                  # informative modality
    assert abs(abl["without_TXT"]["delta_macro_f1"]) < 0.05            # noise modality
    assert "decay_off" in abl and model.fusion.decay                   # restored afterwards
    assert m["uncertainty"]["total"]["error_auroc"] > 0.6              # uncertainty flags errors
    assert set(m["uncalibrated"]) == {"ece_15", "nll", "brier", "macro_f1"}
    assert m["nll"] <= m["uncalibrated"]["nll"] + 0.05                 # T fitted to lower val NLL
    assert "uncalibrated" not in ev.evaluate(model, test, 1.0, passes=2, ablations=False, latency_runs=0)["metrics"]
    lat = r["latency"][0]
    assert lat["device"] == "cpu" and 0 < lat["p50_ms"] <= lat["p95_ms"]


def test_cli_checkpoint_roundtrip(tmp_path, trained):
    model, val, test = trained
    torch.save({"model": model.state_dict(), "config": model.config, "temperature": 1.3,
                "data": {"datasets": ["synthetic"], "synthetic": True}}, tmp_path / "ck.pt")
    save_batch(test, tmp_path / "test.pt")
    save_batch(val, tmp_path / "val.pt")
    out = tmp_path / "results/t_metrics.json"
    assert ev.main(["--checkpoint", str(tmp_path / "ck.pt"), "--data", str(tmp_path / "test.pt"),
                    "--val", str(tmp_path / "val.pt"), "--out", str(out), "--passes", "4",
                    "--latency-runs", "2"]) == 0
    r = json.loads(out.read_text(encoding="utf-8"))
    assert r["synthetic"] is True and r["job"] == "t" and r["temperature"] != 1.3
    assert {"metrics", "ablations", "latency", "git_commit", "model_config"} <= r.keys()


def test_cli_smoke_marks_synthetic(tmp_path):
    out = tmp_path / "evaluate_smoke_metrics.json"
    assert ev.main(["--smoke", "--out", str(out), "--passes", "2", "--latency-runs", "1", "--no-ablations"]) == 0
    r = json.loads(out.read_text(encoding="utf-8"))
    assert r["synthetic"] is True and "ablations" not in r


def test_load_checkpoint(tmp_path):
    m = FusionClassifier(dim=16, depth=1, heads=2)
    torch.save({"model": m.state_dict(), "config": m.config}, tmp_path / "c.pt")
    m2, ck = ev.load_checkpoint(tmp_path / "c.pt")
    assert not m2.training and m2.config == m.config


def test_baselines_use_prior_not_test_labels():
    import torch
    y = torch.tensor([0, 0, 0, 1, 2, 2])
    b = ev.baselines(torch.tensor([10, 1, 1]), len(y), y)
    assert b["majority"]["accuracy"] == 0.5                      # always predicts class 0
    assert b["majority"]["roc_auc_ovr"] == 0.5                   # constant scores
    assert set(b) == {"majority", "class_prior"} and b["class_prior"]["nll"] > 0


def test_cli_writes_baselines(tmp_path):
    import json
    out = tmp_path / "m.json"
    ev.main(["--smoke", "--out", str(out), "--passes", "2", "--latency-runs", "0", "--no-ablations"])
    m = json.loads(out.read_text())["metrics"]
    assert m["macro_f1"] > m["baselines"]["majority"]["macro_f1"]
