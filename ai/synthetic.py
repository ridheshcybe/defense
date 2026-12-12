"""Synthetic event sets for CPU smoke tests (T38/T62). NOT data: anything trained or
evaluated on this is labelled `synthetic` and must never appear in Paper 1 tables.

Each event has N observations from random modalities and ages. The incident type is
written into a fixed direction of the embedding of *fresh* observations of an informative
modality; stale and uninformative observations carry noise. So a model should (a) learn
to trust fresh observations (temporal decay) and (b) lose accuracy when the informative
modality is removed (ablation).
"""
from __future__ import annotations

import torch

from ai import MODALITIES


def make_events(n: int = 512, obs: int = 6, dim: int = 32, num_types: int = 7, seed: int = 0,
                informative: tuple[str, ...] = ("HS", "MS"), fresh_days: float = 3.0,
                max_age: float = 30.0, signal: float = 3.0, task_seed: int = 1234) -> dict:
    """`seed` draws the events; `task_seed` fixes the class prototypes, so train/val/test
    splits drawn with different seeds share one task."""
    protos = torch.randn(num_types, dim, generator=torch.Generator().manual_seed(task_seed))
    g = torch.Generator().manual_seed(seed)
    protos = protos / protos.norm(dim=1, keepdim=True)
    y = torch.randint(0, num_types, (n,), generator=g)
    modality = torch.randint(0, len(MODALITIES), (n, obs), generator=g)
    age = torch.rand(n, obs, generator=g) * max_age
    # guarantee one fresh informative observation per event
    info_idx = torch.tensor([MODALITIES.index(m) for m in informative])
    modality[:, 0] = info_idx[torch.randint(0, len(info_idx), (n,), generator=g)]
    age[:, 0] = torch.rand(n, generator=g) * fresh_days
    emb = torch.randn(n, obs, dim, generator=g)
    useful = torch.isin(modality, info_idx) & (age <= fresh_days)
    emb = emb + signal * useful.unsqueeze(-1) * protos[y].unsqueeze(1)
    # stale informative observations point at a *random* (misleading) class
    stale = torch.isin(modality, info_idx) & (age > fresh_days)
    wrong = torch.randint(0, num_types, (n, obs), generator=g)
    emb = emb + signal * stale.unsqueeze(-1) * protos[wrong]
    mask = torch.ones(n, obs, dtype=torch.bool)
    drop = torch.rand(n, obs, generator=g) < 0.2
    drop[:, 0] = False
    mask &= ~drop
    severity = torch.where(y == 0, torch.zeros_like(y), torch.randint(1, 5, (n,), generator=g))
    return {"emb": emb, "modality": modality, "age": age, "mask": mask, "type": y, "severity": severity}
