"""The combined Colab notebook (notebooks/full_pipeline.ipynb) follows the Colab Job Package rules,
runs the four jobs in order, and its skip / halt logic behaves correctly."""
import json
import subprocess
import sys

import pytest

NB = "notebooks/full_pipeline.ipynb"


def _code():
    nb = json.load(open(NB, encoding="utf-8"))
    return nb, ["".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code"]


def test_notebook_is_up_to_date_with_generator(tmp_path):
    before = open(NB, encoding="utf-8").read()
    subprocess.run([sys.executable, "scripts/build_full_notebook.py"], check=True, capture_output=True)
    assert open(NB, encoding="utf-8").read() == before


def test_follows_colab_rules_and_stage_order():
    nb, code = _code()
    assert nb["metadata"]["accelerator"] == "GPU"
    assert "nvidia-smi" in code[0] and "SystemExit" in code[0]                  # (a) GPU first, loud
    mount = next(i for i, c in enumerate(code) if "drive.mount" in c)
    assert any('"clone"' in c for c in code) and any("pip install" in c for c in code)
    stages = ["pipeline.prepare", "ai.train\"", "ai.train_fusion", "ai.eval_job"]
    idx = [next(i for i, c in enumerate(code) if s in c) for s in stages]
    assert mount < idx[0] < idx[1] < idx[2] < idx[3]                             # (b) Drive first, order
    assert '"--resume"' in code[idx[1]] and '"--resume"' in code[idx[2]]        # (f) auto-resume
    assert "MyDrive/sentinelfusion" in code[mount]                               # (e) Drive paths
    assert all(c["outputs"] == [] for c in nb["cells"] if c["cell_type"] == "code")


def _helpers(base):
    _, code = _code()
    helper = next(c for c in code if "def stop_if_unfinished" in c)
    ns = {"BASE": str(base), "REPO": "."}
    exec(helper, ns)
    return ns


def test_skip_and_halt_logic(tmp_path):
    (tmp_path / "results").mkdir()
    h = _helpers(tmp_path)
    assert not h["finished"]("train_encoder_metrics.json")
    with pytest.raises(SystemExit, match="session limit"):
        h["stop_if_unfinished"]("train_encoder_metrics.json", "Encoder training")
    p = tmp_path / "results" / "train_encoder_metrics.json"
    p.write_text(json.dumps({"finished": False, "step": 10, "total_steps": 20}))
    with pytest.raises(SystemExit, match="10 / 20"):
        h["stop_if_unfinished"]("train_encoder_metrics.json", "Encoder training")
    p.write_text(json.dumps({"finished": True, "synthetic": True}))
    assert not h["finished"]("train_encoder_metrics.json")                      # smoke runs never count
    p.write_text(json.dumps({"finished": True, "synthetic": False}))
    assert h["finished"]("train_encoder_metrics.json")
    h["stop_if_unfinished"]("train_encoder_metrics.json", "Encoder training")   # no raise
    with pytest.raises(SystemExit, match="exit 3"):
        h["run"]("-c", "raise SystemExit(3)")
