"""T52: zip readers (Sen2Fire, MARIDA) and the resumable prepare job (CPU smoke)."""
import io
import json
import zipfile

import numpy as np
import yaml

from pipeline import prepare
from pipeline import preprocess as pp


def _npz(**arrays) -> bytes:
    b = io.BytesIO()
    np.savez(b, **arrays)
    return b.getvalue()


def _tif(a) -> bytes:
    import tifffile
    b = io.BytesIO()
    tifffile.imwrite(b, a)
    return b.getvalue()


def test_sen2fire_reader(tmp_path):
    img = np.ones((12, 8, 8), np.int16)
    with zipfile.ZipFile(tmp_path / "Sen2Fire.zip", "w") as z:
        for scene in ("scene1", "scene3", "scene9"):
            z.writestr(f"{scene}/{scene}_patch_1_1.npz",
                       _npz(image=img, aerosol=np.zeros((8, 8), np.float32), label=np.eye(8, dtype=np.uint8)))
    scenes = list(pp.read_sen2fire(tmp_path))
    assert [(s.scene_id, s.split, s.x.shape) for s in scenes] == [
        ("scene1_patch_1_1", "train", (13, 8, 8)), ("scene3_patch_1_1", "val", (13, 8, 8))]
    assert scenes[0].y.dtype == np.int16 and scenes[0].y.sum() == 8
    assert list(pp.read_sen2fire(tmp_path, include_aerosol=False))[0].x.shape[0] == 12


def test_marida_reader(tmp_path):
    with zipfile.ZipFile(tmp_path / "MARIDA.zip", "w") as z:
        z.writestr("splits/train_X.txt", "1-12-19_48MYU_0\r\n1-12-19_48MYU_9\r\n")  # _9 missing: skipped
        z.writestr("splits/val_X.txt", "")
        z.writestr("splits/test_X.txt", "")
        z.writestr("patches/S2_1-12-19_48MYU/S2_1-12-19_48MYU_0.tif", _tif(np.ones((4, 4, 11), np.float32)))
        z.writestr("patches/S2_1-12-19_48MYU/S2_1-12-19_48MYU_0_cl.tif",
                   _tif(np.array([[0, 1, 15, 0]] * 4, np.float32)))
    (s,) = list(pp.read_marida(tmp_path))
    assert s.scene_id == "1-12-19_48MYU_0" and s.split == "train" and s.x.shape == (11, 4, 4)
    assert s.y[0].tolist() == [-1, 0, 14, -1]


def job(tmp_path, datasets=("smoke",), **kw):
    j = {"name": "t", "raw_root": str(tmp_path / "raw"), "out_root": str(tmp_path / "out"),
         "metrics": str(tmp_path / "results/t_smoke_metrics.json"), "download": False,
         "datasets": list(datasets)}
    j.update(kw)
    return j


def test_job_runs_then_resumes(tmp_path, monkeypatch):
    m1 = prepare.run_job(job(tmp_path), prepare.Path("configs/preprocess"))
    assert m1["datasets"]["smoke_synthetic"]["status"] == "done"
    assert (tmp_path / "out/smoke_synthetic/manifest.csv").exists()
    assert not any((tmp_path / "out/.staging").iterdir())
    on_disk = json.loads((tmp_path / "results/t_smoke_metrics.json").read_text(encoding="utf-8"))
    assert on_disk["datasets"]["smoke_synthetic"]["counts"]["train"] > 0

    calls = []
    monkeypatch.setattr(pp, "run", lambda *a, **k: calls.append(1))
    m2 = prepare.run_job(job(tmp_path), prepare.Path("configs/preprocess"))
    assert m2["datasets"]["smoke_synthetic"]["status"] == "skipped_done" and not calls


def test_config_change_reprocesses(tmp_path):
    cdir = tmp_path / "cfg"
    cdir.mkdir()
    base = yaml.safe_load(open("configs/preprocess/smoke.yaml", encoding="utf-8"))
    (cdir / "smoke.yaml").write_text(yaml.safe_dump(base), encoding="utf-8")
    prepare.run_job(job(tmp_path), cdir)
    base["tile"] = 32
    (cdir / "smoke.yaml").write_text(yaml.safe_dump(base), encoding="utf-8")
    m = prepare.run_job(job(tmp_path), cdir)
    assert m["datasets"]["smoke_synthetic"]["status"] == "done"
    z = np.load(next((tmp_path / "out/smoke_synthetic/tiles").iterdir()))
    assert z["x"].shape[-1] == 32


def test_missing_manual_and_errors_do_not_stop_job(tmp_path):
    cdir = tmp_path / "cfg"
    cdir.mkdir()
    for n in ("smoke", "indian_pines"):
        (cdir / f"{n}.yaml").write_text(open(f"configs/preprocess/{n}.yaml", encoding="utf-8").read(), encoding="utf-8")
    (cdir / "broken.yaml").write_text(yaml.safe_dump({"dataset": "broken", "reader": "synthetic", "tile": 16,
                                                      "fractions": [0, 0, 1]}), encoding="utf-8")
    m = prepare.run_job(job(tmp_path, datasets=("indian_pines", "broken", "smoke")), cdir)
    st = {k: v["status"] for k, v in m["datasets"].items()}
    assert st == {"indian_pines": "missing_manual", "broken": "error", "smoke_synthetic": "done"}
    assert "403" in m["datasets"]["indian_pines"]["steps"]


def test_cli_exit_codes(tmp_path):
    p = tmp_path / "job.yaml"
    p.write_text(yaml.safe_dump(job(tmp_path)), encoding="utf-8")
    assert prepare.main(["--config", str(p)]) == 0


def test_repo_job_configs_parse():
    for name in ("preprocess", "preprocess_smoke"):
        j = yaml.safe_load(open(f"configs/colab/{name}.yaml", encoding="utf-8"))
        for entry in j["datasets"]:
            prepare.resolve_cfg(entry, prepare.Path("configs/preprocess")).validate()
    assert "MyDrive/sentinelfusion" in yaml.safe_load(open("configs/colab/preprocess.yaml"))["out_root"]


def test_notebook_follows_colab_rules():
    nb = json.load(open("notebooks/preprocess.ipynb", encoding="utf-8"))
    code = ["".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code"]
    assert "nvidia-smi" in code[0] and "SystemExit" in code[0]          # (a) GPU first, loud
    mount = next(i for i, c in enumerate(code) if "drive.mount" in c)
    run = next(i for i, c in enumerate(code) if "pipeline.prepare" in c)
    assert mount < run                                                   # (b) Drive before work
    assert any("git clone" in c or '"clone"' in c for c in code)        # (c) clone/pull
    assert any("pip install" in c for c in code)                         # (d) install
    assert all(c["outputs"] == [] for c in nb["cells"] if c["cell_type"] == "code")
