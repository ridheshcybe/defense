"""T39 tests: evaluation + registration job."""
import json

import pytest

torch = pytest.importorskip("torch")

from ai import eval_job as EJ  # noqa: E402
from ai import train_fusion as TF  # noqa: E402
from ai.registry import Registry  # noqa: E402
from tests.test_train_fusion import cfg as fusion_cfg, write_embeddings  # noqa: E402

pytestmark = pytest.mark.torch


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    """One small trained fusion model, marked NON-synthetic to exercise promotion."""
    base = tmp_path_factory.mktemp("t39")
    write_embeddings(base / "emb")
    c = fusion_cfg(base / "run", steps=40)
    c["synthetic"] = False
    r = TF.train(c, log=lambda *a: None)
    enc = base / "run/ck/encoder_final.pt"
    enc.write_bytes(b"encoder weights")
    return base, r


def job(base, **kw):
    c = {**EJ.DEFAULTS, "checkpoint": str(base / "run/ck/fusion_final.pt"),
         "test_data": str(base / "run/ev/test.pt"), "val_data": str(base / "run/ev/val.pt"),
         "metrics_out": str(base / "results/fusion_eval_metrics.json"),
         "registry": str(base / "results/registry.json"),
         "companions": {"encoder": str(base / "run/ck/encoder_final.pt")}, "passes": 3, "latency_runs": 2}
    c.update(kw)
    return c


def test_evaluate_register_promote_and_rerun(trained):
    base, _ = trained
    r = EJ.run(job(base), log=lambda *a: None)
    assert r["synthetic"] is False and r["registered"] == {"version": 1, "stage": "production"}
    m = json.loads((base / "results/fusion_eval_metrics.json").read_text(encoding="utf-8"))
    assert {"metrics", "ablations", "latency", "checkpoint_sha256"} <= m.keys()
    reg = Registry(base / "results/registry.json")
    path, e = reg.resolve("fusion")
    assert path.name == "fusion_final.pt" and "encoder" in e["companions"] and reg.verify() == []
    logs = []
    r2 = EJ.run(job(base), log=logs.append)                   # re-run: no re-eval, same entry
    assert any("already done" in s for s in logs) and r2["registered"]["version"] == 1
    assert len(reg.entries("fusion")) == 1


def test_synthetic_not_registered_unless_allowed(trained, tmp_path):
    base, _ = trained
    out = tmp_path / "syn_metrics.json"
    j = job(base, metrics_out=str(out), registry=str(tmp_path / "reg.json"))
    EJ.run(j, log=lambda *a: None)
    m = json.loads(out.read_text(encoding="utf-8"))
    m["synthetic"] = True                                     # pretend it was a synthetic run
    out.write_text(json.dumps(m), encoding="utf-8")
    Registry(tmp_path / "reg.json").path.unlink()
    r = EJ.run(j, log=lambda *a: None)
    assert r["registered"] is None and not (tmp_path / "reg.json").exists()
    r = EJ.run({**j, "allow_synthetic": True}, log=lambda *a: None)
    assert r["registered"]["stage"] == "candidate"            # never promoted


def test_missing_inputs(trained, tmp_path):
    base, _ = trained
    with pytest.raises(FileNotFoundError, match="T38"):
        EJ.run(job(base, checkpoint=str(tmp_path / "none.pt")))
    with pytest.raises(FileNotFoundError, match="companion"):
        EJ.run(job(base, metrics_out=str(tmp_path / "m.json"), registry=str(tmp_path / "r.json"),
                   companions={"encoder": str(tmp_path / "nope.pt")}), log=lambda *a: None)


def test_colab_config_and_notebook():
    c = EJ.load_config("configs/eval_fusion.yaml")
    assert c["promote"] and not c["allow_synthetic"] and c["passes"] == 20
    assert c["registry"].endswith("results/registry.json") and "encoder" in c["companions"]
    s = EJ.load_config("configs/eval_fusion_smoke.yaml")
    assert s["allow_synthetic"] and "smoke" in s["metrics_out"]
    nb = json.load(open("notebooks/eval_fusion.ipynb", encoding="utf-8"))
    code = ["".join(x["source"]) for x in nb["cells"] if x["cell_type"] == "code"]
    assert "nvidia-smi" in code[0]
    mount = next(i for i, s in enumerate(code) if "drive.mount" in s)
    run = next(i for i, s in enumerate(code) if "ai.eval_job" in s)
    assert mount < run
