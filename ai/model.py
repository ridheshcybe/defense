"""Fusion + heads over per-observation embeddings.

Encoders run once per observation (T37) and their embeddings are cached; this model is
what T38 trains and T62 evaluates. A batch is a dict of tensors:

    emb (B, N, d)  modality (B, N) long  age (B, N) days  mask (B, N) bool
    type (B,) long target           severity (B,) long target, -1 = unknown
"""
from __future__ import annotations

import torch
from torch import nn

from ai import EMBED_DIM
from ai.fusion import FusionTransformer
from ai.heads import IncidentHeads


class FusionClassifier(nn.Module):
    def __init__(self, dim: int = EMBED_DIM, depth: int = 4, heads: int = 8, dropout: float = 0.1,
                 decay: bool = True, num_types: int = 7, num_severity: int = 5):
        super().__init__()
        self.config = dict(dim=dim, depth=depth, heads=heads, dropout=dropout, decay=decay,
                           num_types=num_types, num_severity=num_severity)
        self.fusion = FusionTransformer(dim, depth, heads, dropout, decay)
        self.heads = IncidentHeads(dim, num_types, num_severity, dropout)

    def forward(self, batch: dict) -> dict:
        f = self.fusion(batch["emb"], batch["modality"], batch["age"], batch.get("mask"))
        out = self.heads(f["cls"])
        out["attn"] = f["attn"]
        return out


def subset(batch: dict, idx) -> dict:
    return {k: v[idx] for k, v in batch.items()}


def to_device(batch: dict, device) -> dict:
    return {k: v.to(device) for k, v in batch.items()}


def save_batch(batch: dict, path) -> None:
    torch.save({k: v.cpu() for k, v in batch.items()}, path)


def load_batch(path) -> dict:
    return torch.load(path, map_location="cpu", weights_only=True)
