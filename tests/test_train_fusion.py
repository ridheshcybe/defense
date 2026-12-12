"""T38 tests: event builder and resumable fusion training."""
import json

import pytest

torch = pytest.importorskip("torch")

from ai import INCIDENT_TYPES  # noqa: E402
from ai import evaluate as ev  # noqa: E402
from ai import train_fusion as TF  # noqa: E402
from ai.events import build_events, tile_labels  # noqa: E402

pytestmark = pytest.mark.torch
I = INCIDENT_TYPES.index


def test_tile_labels_min_frac_priority_and_drop():
    hist = torch.tensor([[90, 10, 0], [99, 1, 0], [0, 50, 50], [0, 0, 0]])
    rules = {"flood": {"classes": [1], "min_frac": 0.05}, "wildfire": {"classes": [2], "min_frac": 0.05}}
    lab, keep = tile_labels(hist, rules)
    assert lab.tolist()[:3] == [I("flood"), I("none"), I("flood")]       # first rule wins ties
    assert keep.tolist() == [True, True, True, False]                     # unlabelled tile dropped


def emb_file(name, n=10, d=8, scenes=2, pos=(), split="train", modality="MS"):
    hist = torch.tensor([[1, 9] if i in pos else [10, 0] for i in range(n)])
    return {"dataset": name, "split": split, "modality": modality, "emb": torch.randn(n, d).half(),
            "class_hist": hist, "sample_id": [f"{name}_{i}" for i in range(n)],
            "scene_id": [f"s{i % scenes}" for i in range(n)], "label": torch.zeros(n)}


def test_build_events_grouping_chunking_and_padding():
    f = emb_file("sen1floods11", n=10, scenes=2, pos=(0,))
    rules = {"sen1floods11": {"flood": {"classes": [1], "min_frac": 0.5}}}
    b = build_events([f], rules, max_obs=3, group="scene")
    # scene s0 has tiles 0,2,4,6,8 -> chunks of 3+2; s1 has 1,3,5,7,9 -> 3+2
    assert b["emb"].shape == (4, 3, 8) and b["mask"].sum().item() == 10
    assert b["type"].tolist() == [I("flood"), I("none"), I("none"), I("none")]
    assert b["severity"].tolist() == [-1, 0, 0, 0]                      # incident severity unknown
    assert not b["age"].any() and b["meta"]["temporal_signal"] is False
    single = build_events([f], rules, max_obs=3, group="single")
    assert single["emb"].shape[0] == 10 and single["mask"].sum(1).eq(1).all()
    unknown = build_events([emb_file("other", pos=(1,))], rules, group="single")
    assert unknown["type"].eq(0).all()                                  # no rules -> none
    with pytest.raises(ValueError, match="class_hist"):
        build_events([{k: v for k, v in f.items() if k != "class_hist"}], rules)


def write_embeddings(d, n=120, dim=16, seed=0):
    """Learnable toy embeddings: positives shifted along a fixed random direction.
    (Not the all-ones direction: LayerNorm subtracts the per-token mean and would erase it.)"""
    g = torch.Generator().manual_seed(seed)
    direction = torch.randn(dim, generator=g)
    direction /= direction.norm()
    d.mkdir(parents=True, exist_ok=True)
    for split, m in (("train", n), ("val", n // 2), ("test", n // 2)):
        pos = torch.rand(m, generator=g) < 0.4
        emb = torch.randn(m, dim, generator=g) + 3.0 * pos[:, None] * direction
        hist = torch.stack([torch.where(pos, 2, 10), torch.where(pos, 8, 0)], 1)
        torch.save({"dataset": "toy", "split": split, "modality": "MS", "emb": emb.half(), "class_hist": hist,
                    "sample_id": [f"{split}{i}" for i in range(m)], "scene_id": [f"{split}{i}" for i in range(m)],
                    "label": pos.long()}, d / f"toy_{split}.pt")


def cfg(tmp_path, **train):
    c = TF.load_config("configs/train_fusion_smoke.yaml")
    c.pop("smoke_prereq")
    c["data"] = {"embeddings_dir": str(tmp_path.parent / "emb"), "datasets": ["toy"]}
    c["label_map"] = {"toy": {"flood": {"classes": [1], "min_frac": 0.5}}}
    c["events"] = {"max_obs": 2, "group": "single"}
    c["train"].update({"steps": 30, "ckpt_every": 10, "eval_every": 0, **train})
    c["out"] = {"events_dir": str(tmp_path / "ev"), "checkpoint_dir": str(tmp_path / "ck"),
                "metrics": str(tmp_path / "results/f_smoke_metrics.json")}
    return c


@pytest.fixture
def base(tmp_path):
    write_embeddings(tmp_path / "emb")
    return tmp_path


def quiet(*a, **k):
    pass


def test_train_outputs_and_evaluate_roundtrip(base):
    c = cfg(base / "a", steps=80)
    r = TF.train(c, log=quiet)
    assert r["finished"] and r["synthetic"] and r["temperature"] > 0
    assert r["test"]["macro_f1"] > 0.7 and r["data"]["temporal_signal"] is False
    assert (base / "a/ev/events_meta.json").exists()
    out = base / "a/results/eval_metrics.json"
    assert ev.main(["--checkpoint", r["checkpoint"], "--data", str(base / "a/ev/test.pt"),
                    "--out", str(out), "--passes", "3", "--latency-runs", "2"]) == 0
    e = json.loads(out.read_text(encoding="utf-8"))
    assert e["synthetic"] is True and e["data"]["label_map"] == c["label_map"]


def test_exact_resume(base):
    TF.train(cfg(base / "a"), log=quiet)
    b = cfg(base / "b", max_steps_per_session=7)
    runs = [TF.train(b, log=quiet) for _ in range(5)]          # 7+7+7+7+2 = 30 steps
    assert [r["finished"] for r in runs] == [False, False, False, False, True]
    wa = torch.load(base / "a/ck/fusion_final.pt", weights_only=False)["model"]
    wb = torch.load(base / "b/ck/fusion_final.pt", weights_only=False)["model"]
    for k in wa:
        torch.testing.assert_close(wa[k], wb[k], msg=k)


def test_changed_config_refuses_resume_and_rebuilds_events(base):
    c = cfg(base / "a", max_steps_per_session=5)
    TF.train(c, log=quiet)
    c["label_map"]["toy"]["flood"]["min_frac"] = 0.9
    logs = []
    with pytest.raises(RuntimeError, match="different config"):
        TF.train(c, log=logs.append)
    assert any("rebuilding events" in m for m in logs)


def test_balanced_sampling_and_purity():
    import numpy as np
    labels = np.array([0] * 95 + [1] * 5)
    b = TF.step_batch(100, labels, 2000, 0, 3, True)
    assert 0.35 < (labels[b] == 1).mean() < 0.65
    assert (TF.step_batch(100, labels, 8, 0, 3, True) == TF.step_batch(100, labels, 8, 0, 3, True)).all()


def test_colab_config_and_notebook():
    c = TF.load_config("configs/train_fusion.yaml")
    assert c["label_map"]["marida"]["algal_bloom"]["classes"] == [1, 2]
    assert c["out"]["checkpoint_dir"].startswith("/content/drive/MyDrive/sentinelfusion/")
    nb = json.load(open("notebooks/train_fusion.ipynb", encoding="utf-8"))
    code = ["".join(x["source"]) for x in nb["cells"] if x["cell_type"] == "code"]
    assert "nvidia-smi" in code[0]
    mount = next(i for i, s in enumerate(code) if "drive.mount" in s)
    run = next(i for i, s in enumerate(code) if "ai.train_fusion" in s)
    assert mount < run and "--resume" in code[run]
