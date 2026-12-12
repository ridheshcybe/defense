"""T51 CPU smoke tests for pipeline.preprocess (synthetic cubes, runs in seconds)."""
import csv
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from pipeline import preprocess as pp


def cfg(**kw) -> pp.Config:
    base = dict(dataset="t", reader="synthetic", tile=16, block=2, fractions=(0.6, 0.2, 0.2),
                reader_args={"scenes": 2, "bands": 5, "height": 96, "width": 96, "seed": 1})
    base.update(kw)
    return pp.Config(**base)


def manifest(out: Path, ds: str = "t") -> list[dict]:
    with (out / ds / "manifest.csv").open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_smoke_run_writes_tiles_manifest_stats(tmp_path):
    stats = pp.run(cfg(), None, tmp_path)
    rows = manifest(tmp_path)
    assert len(rows) == sum(stats["counts"].values()) > 0
    assert all(stats["counts"][s] > 0 for s in pp.SPLITS)
    for r in rows:
        z = np.load(tmp_path / "t" / r["path"])
        assert z["x"].shape == (5, 16, 16) and z["x"].dtype == np.float16
        assert z["y"].shape == (16, 16)
        assert int(r["label"]) in range(3)
    assert stats["manifest_sha256"] == hashlib.sha256((tmp_path / "t/manifest.csv").read_bytes()).hexdigest()
    assert stats["stats_from"] == "train" and len(stats["mean"]) == 5


def test_deterministic(tmp_path):
    a = pp.run(cfg(), None, tmp_path / "a")
    b = pp.run(cfg(), None, tmp_path / "b")
    assert a["manifest_sha256"] == b["manifest_sha256"]


def test_blocks_never_split_across_splits(tmp_path):
    pp.run(cfg(), None, tmp_path)
    blocks: dict = {}
    for r in manifest(tmp_path):
        key = (r["scene_id"], int(r["row"]) // 32, int(r["col"]) // 32)
        blocks.setdefault(key, set()).add(r["split"])
    assert all(len(s) == 1 for s in blocks.values())


def test_overlapping_tiles_do_not_leak(tmp_path):
    stats = pp.run(cfg(stride=8, block=4), None, tmp_path)
    assert stats["dropped_leakage"] > 0
    rows = manifest(tmp_path)
    for scene in {r["scene_id"] for r in rows}:
        cover = {}
        for r in (r for r in rows if r["scene_id"] == scene):
            r0, c0 = int(r["row"]), int(r["col"])
            for rr in range(r0, r0 + 16):
                for cc in range(c0, c0 + 16):
                    cover.setdefault((rr, cc), set()).add(r["split"])
        assert all(len(s) == 1 for s in cover.values()), "a pixel is shared by two splits"


def test_normalisation_uses_train_only(tmp_path):
    c = cfg()
    stats = pp.run(c, None, tmp_path)
    rows = manifest(tmp_path)
    scenes = {s.scene_id: s for s in pp.read_synthetic(None, **c.reader_args)}
    train = [scenes[r["scene_id"]].x[:, int(r["row"]):int(r["row"]) + 16, int(r["col"]):int(r["col"]) + 16]
             for r in rows if r["split"] == "train"]
    raw_mean = np.concatenate([t.reshape(5, -1) for t in train], axis=1).mean(1)
    np.testing.assert_allclose(stats["mean"], raw_mean, rtol=1e-5)
    xs = np.concatenate([np.load(tmp_path / "t" / r["path"])["x"].astype(np.float32).reshape(5, -1)
                         for r in rows if r["split"] == "train"], axis=1)
    np.testing.assert_allclose(xs.mean(1), 0, atol=0.02)
    np.testing.assert_allclose(xs.std(1), 1, atol=0.02)


def test_nan_tiles_dropped_and_filled(tmp_path):
    c = cfg(reader_args={"scenes": 1, "bands": 3, "height": 64, "width": 64, "nan_frac": 0.02},
            max_nan_frac=0.0, fractions=(1.0, 0.0, 0.0))
    with pytest.raises(RuntimeError):     # every tile has a NaN -> nothing left
        pp.run(c, None, tmp_path / "a")
    c.max_nan_frac = 0.1
    pp.run(c, None, tmp_path / "b")
    for r in manifest(tmp_path / "b"):
        assert np.isfinite(np.load(tmp_path / "b/t" / r["path"])["x"]).all()


def test_scene_level_split_and_ignore_label(tmp_path):
    def fixed(raw):
        y = np.full((32, 32), -1, np.int16)
        y[:16, :16] = 1
        yield pp.Scene("a", np.ones((2, 32, 32), np.float32), y, split="train")
        yield pp.Scene("b", np.zeros((2, 32, 32), np.float32), np.zeros((32, 32), np.int16), split="test")
    pp.READERS["fixed"] = fixed
    try:
        pp.run(pp.Config(dataset="t", reader="fixed", tile=16, min_label_frac=0.5), None, tmp_path)
    finally:
        del pp.READERS["fixed"]
    rows = manifest(tmp_path)
    assert {(r["scene_id"], r["split"]) for r in rows} == {("a", "train"), ("b", "test")}
    assert sum(r["scene_id"] == "a" for r in rows) == 1      # 3 of 4 tiles have no labels
    assert [r["label"] for r in rows if r["scene_id"] == "a"] == ["1"]


def test_refuses_to_clobber_without_overwrite(tmp_path):
    pp.run(cfg(), None, tmp_path)
    with pytest.raises(FileExistsError):
        pp.run(cfg(), None, tmp_path)
    pp.run(cfg(), None, tmp_path, overwrite=True)


def test_bad_fractions():
    with pytest.raises(ValueError):
        cfg(fractions=(0.5, 0.2, 0.2)).validate()


def test_mat_reader(tmp_path):
    from scipy.io import savemat
    cube = np.arange(4 * 5 * 3, dtype=np.float32).reshape(4, 5, 3)
    savemat(tmp_path / "c.mat", {"cube": cube})
    savemat(tmp_path / "g.mat", {"gt": np.array([[0, 1, 2, 0, 0]] * 4, dtype=np.uint8)})
    (s,) = pp.read_mat(tmp_path, "c.mat", "cube", "g.mat", "gt")
    assert s.x.shape == (3, 4, 5) and s.x[1, 0, 0] == 1
    assert s.y[0].tolist() == [-1, 0, 1, -1, -1]


def test_sen1floods11_reader(tmp_path):
    import tifffile
    hand = tmp_path / "v1.1/data/flood_events/HandLabeled"
    splits = tmp_path / "v1.1/splits/flood_handlabeled"
    for d in ("S2Hand", "LabelHand"):
        (hand / d).mkdir(parents=True)
    splits.mkdir(parents=True)
    tifffile.imwrite(hand / "S2Hand/X_1_S2Hand.tif", np.ones((13, 8, 8), np.int16))
    tifffile.imwrite(hand / "LabelHand/X_1_LabelHand.tif", np.full((8, 8), 1, np.int16))
    (splits / "flood_train_data.csv").write_text("X_1_S1Hand.tif,X_1_LabelHand.tif\nX_2_S1Hand.tif,X_2_LabelHand.tif\n",
                                                 encoding="utf-8")
    (splits / "flood_valid_data.csv").write_text("", encoding="utf-8")
    (splits / "flood_test_data.csv").write_text("", encoding="utf-8")
    scenes = list(pp.read_sen1floods11(tmp_path))
    assert [(s.scene_id, s.split, s.x.shape) for s in scenes] == [("X_1", "train", (13, 8, 8))]


def test_cli_with_repo_smoke_config(tmp_path, capsys):
    assert pp.main(["--config", "configs/preprocess/smoke.yaml", "--out", str(tmp_path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["dataset"] == "smoke_synthetic" and out["counts"]["train"] > 0


@pytest.mark.parametrize("name", ["smoke", "sen1floods11", "indian_pines", "salinas"])
def test_repo_configs_parse(name):
    c = pp.load_config(Path(f"configs/preprocess/{name}.yaml"))
    c.validate()
    assert c.reader in pp.READERS
