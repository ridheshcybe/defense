"""Preprocessing (T51): scenes -> tiles, spatially-blocked splits, train-only normalisation,
manifest.csv.

Input is any *reader*: an iterator of `Scene` (a cube (C, H, W) plus an optional per-pixel
label map). Output under `<out>/<dataset>/`:

    tiles/<sample_id>.npz   x: float16 (C, T, T) normalised; y: int16 (T, T) if labelled
    manifest.csv            sample_id, dataset, split, path, modality, label, scene_id, row,
                            col, size, bands, nan_frac, label_frac
    stats.json              per-band mean/std from TRAIN tiles only, config, counts, hashes

Splits (spec section 6): tiles are grouped into blocks of `block` x `block` tiles and whole
blocks go to one split (deterministic hash), so neighbouring pixels never straddle
train/test. With overlapping tiles (stride < tile) any tile whose footprint touches a block
of another split is dropped (leakage guard). Readers may instead fix a scene-level split
(e.g. Sen1Floods11's official CSVs); then every tile of that scene takes it.

CLI:
    python -m pipeline.preprocess --config configs/preprocess/smoke.yaml
    python -m pipeline.preprocess --config configs/preprocess/sen1floods11.yaml --raw <dir> --out <dir>
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Iterator

import numpy as np
import yaml

SPLITS = ("train", "val", "test")


@dataclass
class Scene:
    scene_id: str
    x: np.ndarray                     # (C, H, W), any numeric dtype; NaN = missing
    y: np.ndarray | None = None       # (H, W) int, `ignore_label` = unlabelled
    split: str | None = None          # fixed scene-level split, overrides blocking
    meta: dict = field(default_factory=dict)


@dataclass
class Config:
    dataset: str
    reader: str
    modality: str = "HS"
    reader_args: dict = field(default_factory=dict)
    tile: int = 32
    stride: int | None = None         # default = tile (no overlap)
    block: int = 4                    # tiles per block side for spatial splits
    fractions: tuple[float, float, float] = (0.7, 0.15, 0.15)
    seed: int = 0
    ignore_label: int = -1
    max_nan_frac: float = 0.05
    min_label_frac: float = 0.0       # drop labelled tiles with fewer labelled pixels
    nodata: float | None = None       # raw value treated as missing (NaN)
    bands: list[int] | None = None    # band subset (after reading)

    @classmethod
    def from_dict(cls, d: dict) -> "Config":
        d = dict(d)
        if "fractions" in d:
            d["fractions"] = tuple(d["fractions"])
        return cls(**d)

    def validate(self) -> None:
        if abs(sum(self.fractions) - 1) > 1e-6 or len(self.fractions) != 3:
            raise ValueError("fractions must be 3 numbers summing to 1")
        if self.tile <= 0 or (self.stride or self.tile) <= 0 or self.block <= 0:
            raise ValueError("tile, stride and block must be positive")


# ---------------------------------------------------------------- readers

Reader = Callable[..., Iterator[Scene]]
READERS: dict[str, Reader] = {}


def reader(name: str):
    def deco(fn: Reader) -> Reader:
        READERS[name] = fn
        return fn
    return deco


@reader("synthetic")
def read_synthetic(raw: Path | None, scenes: int = 2, bands: int = 8, height: int = 96,
                   width: int = 96, classes: int = 3, seed: int = 0, nan_frac: float = 0.0) -> Iterator[Scene]:
    """Deterministic fake cubes for CPU smoke tests: smooth class regions with distinct spectra."""
    rng = np.random.default_rng(seed)
    spectra = rng.uniform(100, 1000, size=(classes, bands)).astype(np.float32)
    for s in range(scenes):
        yy, xx = np.mgrid[0:height, 0:width]
        phase = rng.uniform(0, 2 * np.pi)
        field_ = np.sin(xx / 13 + phase) + np.cos(yy / 17 - phase)
        y = np.digitize(field_, np.linspace(field_.min(), field_.max(), classes + 1)[1:-1]).astype(np.int16)
        x = spectra[y].transpose(2, 0, 1) + rng.normal(0, 20, size=(bands, height, width)).astype(np.float32)
        if nan_frac:
            x[:, rng.random((height, width)) < nan_frac] = np.nan
        yield Scene(f"syn{s:03d}", x.astype(np.float32), y)


@reader("npy")
def read_npy(raw: Path, pattern: str = "*.npy", label_suffix: str = "_gt") -> Iterator[Scene]:
    """Directory of `<scene>.npy` cubes (C, H, W) with optional `<scene>_gt.npy` labels."""
    for p in sorted(Path(raw).glob(pattern)):
        if p.stem.endswith(label_suffix):
            continue
        gt = p.with_name(p.stem + label_suffix + ".npy")
        yield Scene(p.stem, np.load(p), np.load(gt) if gt.exists() else None)


@reader("mat")
def read_mat(raw: Path, cube_file: str, cube_key: str, gt_file: str | None = None,
             gt_key: str | None = None, label_offset: int = -1) -> Iterator[Scene]:
    """MATLAB cube (H, W, C), e.g. Indian Pines / Salinas. GT 0 = unlabelled; with the
    default label_offset -1 classes become 0..K-1 and unlabelled becomes -1."""
    from scipy.io import loadmat  # lazy: only needed for .mat datasets
    x = loadmat(Path(raw) / cube_file)[cube_key].astype(np.float32).transpose(2, 0, 1)
    y = None
    if gt_file:
        y = loadmat(Path(raw) / gt_file)[gt_key].astype(np.int16) + label_offset
    yield Scene(Path(cube_file).stem, x, y)


@reader("sen1floods11")
def read_sen1floods11(raw: Path, modality_dir: str = "S2Hand",
                      split_files: dict | None = None) -> Iterator[Scene]:
    """Sen1Floods11 v1.1 hand-labelled chips with the official split CSVs.

    raw = <data/raw>/sen1floods11 (as written by pipeline.datasets). Label -1 = no data,
    0 = not water, 1 = water. Chips are scene-level split (official), not block split.
    """
    import tifffile  # lazy
    root = Path(raw) / "v1.1"
    hand = root / "data/flood_events/HandLabeled"
    split_files = split_files or {"train": "flood_train_data.csv", "val": "flood_valid_data.csv",
                                  "test": "flood_test_data.csv"}
    for split, fname in split_files.items():
        with (root / "splits/flood_handlabeled" / fname).open(encoding="utf-8") as fh:
            for row in csv.reader(fh):
                if not row:
                    continue
                chip = row[0].rsplit("_", 1)[0]          # e.g. Ghana_103272
                xp = hand / modality_dir / f"{chip}_{modality_dir}.tif"
                yp = hand / "LabelHand" / f"{chip}_LabelHand.tif"
                if not (xp.exists() and yp.exists()):
                    continue                              # partial download: skip quietly
                yield Scene(chip, tifffile.imread(xp), tifffile.imread(yp).astype(np.int16), split=split)


@reader("sen2fire")
def read_sen2fire(raw: Path, archive: str = "Sen2Fire.zip", include_aerosol: bool = True,
                  scene_splits: dict | None = None) -> Iterator[Scene]:
    """Sen2Fire patches read straight from the Zenodo zip (raw stays untouched).

    Each npz: image (12, 512, 512) int16, aerosol (512, 512) float32 (Sentinel-5P),
    label (512, 512) uint8 fire mask. Default split follows the Sen2Fire paper
    (scenes 1-2 train, 3 val, 4 test); override with scene_splits.
    """
    import io
    import zipfile
    scene_splits = scene_splits or {"scene1": "train", "scene2": "train", "scene3": "val", "scene4": "test"}
    with zipfile.ZipFile(Path(raw) / archive) as z:
        for name in sorted(n for n in z.namelist() if n.endswith(".npz")):
            folder = name.split("/")[-2]
            if folder not in scene_splits:
                continue
            d = np.load(io.BytesIO(z.read(name)))
            x = d["image"].astype(np.float32)
            if include_aerosol:
                x = np.concatenate([x, d["aerosol"][None].astype(np.float32)])
            yield Scene(Path(name).stem, x, d["label"].astype(np.int16), split=scene_splits[folder])


@reader("marida")
def read_marida(raw: Path, archive: str = "MARIDA.zip") -> Iterator[Scene]:
    """MARIDA patches from the Zenodo zip with the official splits/{train,val,test}_X.txt.

    Patch: (256, 256, 11) float32 reflectance; *_cl.tif: 0 = unlabelled, 1..15 classes
    (see labels_mapping.txt). Labels are shifted to -1 = unlabelled, 0..14 = classes.
    """
    import io
    import zipfile
    import tifffile  # lazy
    with zipfile.ZipFile(Path(raw) / archive) as z:
        names = set(z.namelist())
        prefix = next((n[: -len("splits/train_X.txt")] for n in names if n.endswith("splits/train_X.txt")), "")
        for split, fname in (("train", "train_X.txt"), ("val", "val_X.txt"), ("test", "test_X.txt")):
            for pid in z.read(f"{prefix}splits/{fname}").decode("utf-8").split():
                tile_dir = "S2_" + pid.rsplit("_", 1)[0]
                xp = f"{prefix}patches/{tile_dir}/S2_{pid}.tif"
                yp = f"{prefix}patches/{tile_dir}/S2_{pid}_cl.tif"
                if xp not in names or yp not in names:
                    continue
                x = tifffile.imread(io.BytesIO(z.read(xp))).astype(np.float32).transpose(2, 0, 1)
                y = tifffile.imread(io.BytesIO(z.read(yp))).astype(np.int16) - 1
                yield Scene(pid, x, y, split=split)


# ---------------------------------------------------------------- splitting

def block_split(scene_id: str, br: int, bc: int, seed: int, fractions) -> str:
    h = hashlib.sha256(f"{seed}:{scene_id}:{br}:{bc}".encode()).digest()
    u = int.from_bytes(h[:8], "big") / 2**64
    edges = np.cumsum(fractions)
    for name, e in zip(SPLITS, edges):
        if u < e:
            return name
    return SPLITS[-1]


@dataclass
class TileRef:
    scene_id: str
    row: int
    col: int
    split: str


def plan_tiles(scene: Scene, cfg: Config) -> tuple[list[TileRef], int]:
    """Tile positions + split for one scene. Returns (tiles, n_dropped_for_leakage)."""
    _, H, W = scene.x.shape
    T, S = cfg.tile, cfg.stride or cfg.tile
    bpx = cfg.block * S  # block size in pixels
    tiles, dropped = [], 0
    for r in range(0, H - T + 1, S):
        for c in range(0, W - T + 1, S):
            if scene.split:
                tiles.append(TileRef(scene.scene_id, r, c, scene.split))
                continue
            corners = {(rr // bpx, cc // bpx) for rr in (r, r + T - 1) for cc in (c, c + T - 1)}
            splits = {block_split(scene.scene_id, br, bc, cfg.seed, cfg.fractions) for br, bc in corners}
            if len(splits) > 1:
                dropped += 1
                continue
            tiles.append(TileRef(scene.scene_id, r, c, splits.pop()))
    return tiles, dropped


# ---------------------------------------------------------------- core

def _prep_cube(scene: Scene, cfg: Config) -> np.ndarray:
    x = scene.x.astype(np.float32, copy=True)
    if cfg.bands is not None:
        x = x[cfg.bands]
    if cfg.nodata is not None:
        x[x == cfg.nodata] = np.nan
    return x


def _tile_ok(xt: np.ndarray, yt: np.ndarray | None, cfg: Config) -> tuple[bool, float, float]:
    nan_frac = float(np.isnan(xt).any(axis=0).mean())
    label_frac = float((yt != cfg.ignore_label).mean()) if yt is not None else 0.0
    ok = nan_frac <= cfg.max_nan_frac and (yt is None or label_frac >= cfg.min_label_frac)
    return ok, nan_frac, label_frac


class _Welford:
    """Per-band running mean/variance over pixels, NaN-aware, float64."""

    def __init__(self, bands: int):
        self.n = np.zeros(bands)
        self.sum = np.zeros(bands)
        self.sq = np.zeros(bands)

    def update(self, xt: np.ndarray) -> None:
        flat = xt.reshape(xt.shape[0], -1).astype(np.float64)
        valid = ~np.isnan(flat)
        self.n += valid.sum(1)
        flat = np.where(valid, flat, 0.0)
        self.sum += flat.sum(1)
        self.sq += (flat ** 2).sum(1)

    def result(self) -> tuple[np.ndarray, np.ndarray]:
        n = np.maximum(self.n, 1)
        mean = self.sum / n
        var = np.maximum(self.sq / n - mean ** 2, 0)
        std = np.sqrt(var)
        std[std < 1e-6] = 1.0
        return mean, std


def run(cfg: Config, raw: Path | None, out: Path, overwrite: bool = False) -> dict:
    cfg.validate()
    read = READERS[cfg.reader]
    dst = Path(out) / cfg.dataset
    if dst.exists():
        if not overwrite:
            raise FileExistsError(f"{dst} exists; pass --overwrite to rebuild processed data")
        shutil.rmtree(dst)
    (dst / "tiles").mkdir(parents=True)
    T = cfg.tile

    # Pass 1: plan tiles, filter, accumulate TRAIN statistics.
    acc: _Welford | None = None
    kept: list[tuple[TileRef, float, float]] = []
    dropped_leak = dropped_quality = 0
    for scene in read(raw, **cfg.reader_args):
        x = _prep_cube(scene, cfg)
        tiles, leak = plan_tiles(scene, cfg)
        dropped_leak += leak
        for t in tiles:
            xt = x[:, t.row:t.row + T, t.col:t.col + T]
            yt = scene.y[t.row:t.row + T, t.col:t.col + T] if scene.y is not None else None
            ok, nf, lf = _tile_ok(xt, yt, cfg)
            if not ok:
                dropped_quality += 1
                continue
            kept.append((t, nf, lf))
            if t.split == "train":
                acc = acc or _Welford(xt.shape[0])
                acc.update(xt)
    if acc is None:
        raise RuntimeError("no train tiles: check tile size, fractions and quality thresholds")
    mean, std = acc.result()

    # Pass 2: normalise and write.
    by_scene: dict[str, list[tuple[TileRef, float, float]]] = {}
    for k in kept:
        by_scene.setdefault(k[0].scene_id, []).append(k)
    rows = []
    for scene in read(raw, **cfg.reader_args):
        if scene.scene_id not in by_scene:
            continue
        x = (_prep_cube(scene, cfg) - mean[:, None, None].astype(np.float32)) / std[:, None, None].astype(np.float32)
        x = np.nan_to_num(x, nan=0.0)
        for t, nf, lf in by_scene.pop(scene.scene_id):
            sid = f"{cfg.dataset}_{t.scene_id}_r{t.row:05d}_c{t.col:05d}"
            arrays = {"x": x[:, t.row:t.row + T, t.col:t.col + T].astype(np.float16)}
            label = -1
            if scene.y is not None:
                yt = scene.y[t.row:t.row + T, t.col:t.col + T].astype(np.int16)
                arrays["y"] = yt
                vals = yt[yt != cfg.ignore_label]
                label = int(np.bincount(vals - vals.min()).argmax() + vals.min()) if vals.size else -1
            rel = f"tiles/{sid}.npz"
            np.savez_compressed(dst / rel, **arrays)
            rows.append({"sample_id": sid, "dataset": cfg.dataset, "split": t.split, "path": rel,
                         "modality": cfg.modality, "label": label, "scene_id": t.scene_id,
                         "row": t.row, "col": t.col, "size": T, "bands": arrays["x"].shape[0],
                         "nan_frac": round(nf, 4), "label_frac": round(lf, 4)})

    rows.sort(key=lambda r: r["sample_id"])
    with (dst / "manifest.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    manifest_sha = hashlib.sha256((dst / "manifest.csv").read_bytes()).hexdigest()
    counts = {s: sum(r["split"] == s for r in rows) for s in SPLITS}
    stats = {"dataset": cfg.dataset, "config": asdict(cfg), "mean": mean.tolist(), "std": std.tolist(),
             "stats_from": "train", "counts": counts, "dropped_leakage": dropped_leak,
             "dropped_quality": dropped_quality, "manifest_sha256": manifest_sha}
    (dst / "stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    return stats


def load_config(path: Path) -> Config:
    return Config.from_dict(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m pipeline.preprocess")
    ap.add_argument("--config", required=True)
    ap.add_argument("--raw", default=None, help="raw dataset dir (default data/raw/<dataset>)")
    ap.add_argument("--out", default="data/processed")
    ap.add_argument("--overwrite", action="store_true")
    a = ap.parse_args(argv)
    cfg = load_config(Path(a.config))
    raw = Path(a.raw) if a.raw else (None if cfg.reader == "synthetic" else Path("data/raw") / cfg.dataset)
    stats = run(cfg, raw, Path(a.out), overwrite=a.overwrite)
    print(json.dumps({k: stats[k] for k in ("dataset", "counts", "dropped_leakage", "dropped_quality",
                                             "manifest_sha256")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
