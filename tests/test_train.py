"""T37 tests: resumable encoder pre-training job (CPU smoke on synthetic tiles)."""
import json
from pathlib import Path

import pytest

torch = pytest.importorskip("torch")

from ai import train as T  # noqa: E402
from pipeline import preprocess as pp  # noqa: E402

pytestmark = pytest.mark.torch


@pytest.fixture(scope="module")
def tiles(tmp_path_factory):
    root = tmp_path_factory.mktemp("processed")
    pp.run(pp.load_config(Path("configs/preprocess/smoke.yaml")), None, root)
    c = pp.load_config(Path("configs/preprocess/smoke.yaml"))
    c.dataset, c.reader_args = "smoke_b", {**c.reader_args, "bands": 5, "seed": 3}
    pp.run(c, None, root)                                   # second dataset, different band count
    return root


def cfg(tiles, tmp_path, **train):
    c = T.load_config("configs/train_encoder_smoke.yaml")
    c["data"] = {"processed_root": str(tiles), "datasets": ["smoke_synthetic", "smoke_b"]}
    c["train"].update({"steps": 12, "ckpt_every": 4, "eval_every": 0, **train})
    c["out"] = {"checkpoint_dir": str(tmp_path / "ck"), "metrics": str(tmp_path / "results/m_smoke_metrics.json"),
                "embeddings_dir": str(tmp_path / "emb")}
    return c


def quiet(*a, **k):
    pass


def test_full_run_outputs(tiles, tmp_path):
    r = T.train(cfg(tiles, tmp_path), log=quiet)
    assert r["finished"] and r["step"] == 12 and r["synthetic"]
    assert set(r["num_classes"]) == {"smoke_synthetic", "smoke_b"}
    assert set(r["test"]) == {"smoke_synthetic", "smoke_b"} and r["test"]["smoke_b"]["miou"] is not None
    for d in r["test"].values():                                     # H1 baseline beside every mIoU
        assert 0 < d["majority_miou"] <= 1
    assert set(r["data"]["manifest_sha256"]) == {"smoke_synthetic", "smoke_b"}
    ck = tmp_path / "ck"
    assert sorted(p.name for p in ck.glob("step_*.pt")) == ["step_00000008.pt", "step_00000012.pt"]  # keep=2
    assert (ck / "encoder_final.pt").exists() and not list(ck.glob("*.tmp"))
    emb = torch.load(tmp_path / "emb/smoke_b_train.pt", weights_only=False)
    assert emb["emb"].shape[1] == 32 and len(emb["sample_id"]) == emb["emb"].shape[0]
    assert emb["class_hist"].shape == (emb["emb"].shape[0], r["num_classes"]["smoke_b"])
    assert json.loads((tmp_path / "results/m_smoke_metrics.json").read_text(encoding="utf-8"))["finished"]


def test_interrupted_sessions_resume_exactly(tiles, tmp_path):
    """3 sessions of 5 steps (with checkpoints mid-way) == one uninterrupted 12-step run."""
    a = cfg(tiles, tmp_path / "a")
    T.train(a, log=quiet)
    b = cfg(tiles, tmp_path / "b", max_steps_per_session=5)
    logs = []
    r1 = T.train(b, log=logs.append)
    assert not r1["finished"] and r1["step"] == 5 and "test" not in r1
    T.train(b, log=logs.append)
    r3 = T.train(b, log=logs.append)
    assert r3["finished"] and any("resumed from step 10" in m for m in logs)
    wa = torch.load(tmp_path / "a/ck/encoder_final.pt", weights_only=False)["encoder"]
    wb = torch.load(tmp_path / "b/ck/encoder_final.pt", weights_only=False)["encoder"]
    for k in wa:
        torch.testing.assert_close(wa[k], wb[k], msg=k)


def test_rerun_after_finish_is_idempotent(tiles, tmp_path):
    c = cfg(tiles, tmp_path)
    T.train(c, log=quiet)
    r = T.train(c, log=quiet)
    assert r["finished"] and r["step"] == 12


def test_step_sampler_is_pure_and_single_dataset():
    s = T.StepBatchSampler([10, 3], [0, 10], 4, seed=0, start=0, total=50)
    batches = list(s)
    assert batches[7] == T.StepBatchSampler([10, 3], [0, 10], 4, 0, 7, 50).batch(7)
    for b in batches:
        assert all(i < 10 for i in b) or all(10 <= i < 13 for i in b)
    assert len(T.StepBatchSampler([10, 3], [0, 10], 4, 0, 45, 50)) == 5


def test_missing_and_no_datasets(tiles, tmp_path):
    c = cfg(tiles, tmp_path)
    c["data"]["datasets"] = ["smoke_synthetic", "not_there"]
    r = T.train(c, log=quiet)
    assert r["skipped_datasets"] == ["not_there"] and r["datasets"] == ["smoke_synthetic"]
    c["data"]["datasets"] = ["not_there"]
    with pytest.raises(RuntimeError, match="T52"):
        T.train(c, log=quiet)


def test_cli_smoke_config_builds_tiles(tmp_path, monkeypatch):
    c = T.load_config("configs/train_encoder_smoke.yaml")
    c["data"]["processed_root"] = str(tmp_path / "p")
    c["train"]["steps"] = 3
    c["out"] = {"checkpoint_dir": str(tmp_path / "ck"), "metrics": str(tmp_path / "m_smoke_metrics.json")}
    import yaml
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(c), encoding="utf-8")
    assert T.main(["--config", str(p), "--resume"]) == 0
    assert (tmp_path / "p/smoke_synthetic/manifest.csv").exists()


def test_colab_config_and_notebook():
    c = T.load_config("configs/train_encoder.yaml")
    assert c["out"]["checkpoint_dir"].startswith("/content/drive/MyDrive/sentinelfusion/")
    assert c["train"]["max_hours"] < 12 and c["train"]["ckpt_every"] > 0
    nb = json.load(open("notebooks/train_encoder.ipynb", encoding="utf-8"))
    code = ["".join(x["source"]) for x in nb["cells"] if x["cell_type"] == "code"]
    assert "nvidia-smi" in code[0] and "SystemExit" in code[0]
    mount = next(i for i, s in enumerate(code) if "drive.mount" in s)
    run = next(i for i, s in enumerate(code) if "ai.train" in s)
    assert mount < run and "--resume" in code[run]
    assert any("defense.git" in s for s in code)


def test_changed_config_refuses_resume(tiles, tmp_path):
    c = cfg(tiles, tmp_path, max_steps_per_session=3)
    T.train(c, log=quiet)
    c["encoder"]["depth"] = 2
    with pytest.raises(RuntimeError, match="different config"):
        T.train(c, log=quiet)


def test_out_of_range_labels_are_ignored_not_fatal():
    """A pixel class the head does not know (missed while counting classes) must be ignored:
    on GPU an out-of-range cross-entropy target is a device-side assert that kills the run."""
    import torch
    from ai.train import losses
    seg = torch.randn(2, 3, 4, 4)
    x = torch.rand(2, 5, 4, 4)
    out = {"seg": seg, "recon": torch.zeros(2, 16, 4, 4)}
    y = torch.zeros(2, 4, 4, dtype=torch.long)
    y[0, 0, 0] = 7          # out of range for 3 classes
    y[1, 1, 1] = -5         # odd negative nodata value
    total, s, _ = losses(out, x, y, 16, 1.0)
    clean = y.clone(); clean[0, 0, 0] = -1; clean[1, 1, 1] = -1
    ref = torch.nn.functional.cross_entropy(seg, clean, ignore_index=-1)
    assert torch.isfinite(total) and torch.allclose(s, ref)
