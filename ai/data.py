"""Tile dataset over a preprocessed `manifest.csv` (output of pipeline.preprocess).

Tiles are already normalised with train-split statistics: this loader must NOT normalise
again. Labels: -1 = ignore.
"""
from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import Dataset


class TileDataset(Dataset):
    def __init__(self, root: Path | str, split: str | None = None, augment: bool = False,
                 seed: int = 0, limit: int | None = None):
        self.root = Path(root)
        with (self.root / "manifest.csv").open(encoding="utf-8") as fh:
            rows = [r for r in csv.DictReader(fh) if split is None or r["split"] == split]
        self.rows = rows[:limit] if limit else rows
        self.augment = augment
        self.rng = np.random.default_rng(seed)

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, i: int) -> dict:
        r = self.rows[i]
        z = np.load(self.root / r["path"])
        x = z["x"].astype(np.float32)
        y = z["y"].astype(np.int64) if "y" in z.files else np.full(x.shape[1:], -1, np.int64)
        if self.augment:  # flips / 90-degree rotations: label-preserving for overhead imagery
            k = int(self.rng.integers(4))
            x, y = np.rot90(x, k, (1, 2)), np.rot90(y, k)
            if self.rng.random() < 0.5:
                x, y = x[:, :, ::-1], y[:, ::-1]
        return {"x": torch.from_numpy(np.ascontiguousarray(x)), "y": torch.from_numpy(np.ascontiguousarray(y)),
                "label": int(r["label"]), "sample_id": r["sample_id"]}

    def num_classes(self) -> int:
        labels = [int(r["label"]) for r in self.rows if int(r["label"]) >= 0]
        if not labels:
            return 1
        # tile-level majority labels can miss rare pixel classes; scan a few tiles to be safe
        mx = max(labels)
        for r in self.rows[:200]:
            z = np.load(self.root / r["path"])
            if "y" in z.files:
                mx = max(mx, int(z["y"].max()))
        return mx + 1
