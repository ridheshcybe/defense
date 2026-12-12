"""Event builder (T38): T37 embedding files -> padded event batches for FusionClassifier.

An *event* is a set of observations (tile embeddings) with one incident type. Public data
gives single acquisitions, so:
- `group: scene` puts up to `max_obs` tiles of the same scene (same chip / acquisition) in
  one event (spatial context), `group: single` makes one event per tile;
- age is 0 for every observation (no multi-date sequences exist in these sets). The
  temporal-decay path is therefore NOT exercised by real data yet; this is reported in the
  metrics as `temporal_signal: false`. No ages are invented.

Labels come from per-tile class histograms (`class_hist`) and a per-dataset rule:

    label_map:
      sen1floods11: {flood: {classes: [1], min_frac: 0.05}}
      sen2fire:     {wildfire: {classes: [1], min_frac: 0.005}}
      marida:       {algal_bloom: {classes: [1, 2], min_frac: 0.01}}   # dense + sparse sargassum (proxy)

A tile is positive for an incident if those classes cover >= min_frac of its labelled
pixels; an event takes the incident of its positive tiles (the first rule in the map wins
on ties), else `none`. Tiles with no labelled pixels are dropped. Severity is unknown (-1)
for incidents (the public sets have no severity labels) and 0 for `none`; nothing invented.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import torch

from ai import INCIDENT_TYPES, MODALITIES


def tile_labels(hist: torch.Tensor, rules: dict) -> tuple[torch.Tensor, torch.Tensor]:
    """hist (N, K) -> (incident index per tile (N,), keep mask (N,))."""
    total = hist.sum(1)
    keep = total > 0
    label = torch.zeros(len(hist), dtype=torch.long)                # none
    for incident, rule in reversed(list(rules.items())):            # first rule wins
        cls = [c for c in rule["classes"] if c < hist.shape[1]]
        if not cls:
            continue
        frac = hist[:, cls].sum(1).float() / total.clamp_min(1)
        label[frac >= rule["min_frac"]] = INCIDENT_TYPES.index(incident)
    return label, keep


def load_split(emb_dir: Path, datasets: list[str], split: str) -> list[dict]:
    out = []
    for name in datasets:
        p = Path(emb_dir) / f"{name}_{split}.pt"
        if p.exists():
            out.append(torch.load(p, map_location="cpu", weights_only=False))
    return out


def build_events(files: list[dict], label_map: dict, max_obs: int = 8, group: str = "scene") -> dict:
    """Returns a batch dict (emb, modality, age, mask, type, severity) plus `meta`."""
    events: list[tuple[torch.Tensor, int, int]] = []    # (emb (n,d), modality idx, incident)
    per_dataset: dict[str, dict] = {}
    for f in files:
        name = f["dataset"]
        if "class_hist" not in f:
            raise ValueError(f"{name}: embedding file has no class_hist (re-export with current ai.train)")
        rules = label_map.get(name, {})
        lab, keep = tile_labels(f["class_hist"], rules)
        mod = MODALITIES.index(f.get("modality", "MS"))
        groups: dict[str, list[int]] = defaultdict(list)
        for i in torch.nonzero(keep).flatten().tolist():
            key = f["scene_id"][i] if group == "scene" else f["sample_id"][i]
            groups[key].append(i)
        counts = defaultdict(int)
        for key in sorted(groups):
            idx = groups[key]
            for s in range(0, len(idx), max_obs):                   # long scenes -> several events
                chunk = idx[s:s + max_obs]
                labs = [int(lab[i]) for i in chunk if lab[i] != 0]
                inc = min(labs, key=lambda v: list(rules).index(INCIDENT_TYPES[v])) if labs else 0
                events.append((f["emb"][chunk].float(), mod, inc))
                counts[INCIDENT_TYPES[inc]] += 1
        per_dataset[name] = {"tiles": int(keep.sum()), "events": sum(counts.values()), "by_type": dict(counts)}
    if not events:
        raise RuntimeError("no events: check embedding files and label_map")
    d = events[0][0].shape[1]
    n = len(events)
    emb = torch.zeros(n, max_obs, d)
    mask = torch.zeros(n, max_obs, dtype=torch.bool)
    modality = torch.zeros(n, max_obs, dtype=torch.long)
    typ = torch.zeros(n, dtype=torch.long)
    for j, (e, m, inc) in enumerate(events):
        emb[j, :len(e)], mask[j, :len(e)], modality[j, :len(e)], typ[j] = e, True, m, inc
    severity = torch.where(typ == 0, torch.zeros_like(typ), torch.full_like(typ, -1))
    return {"emb": emb, "modality": modality, "age": torch.zeros(n, max_obs), "mask": mask,
            "type": typ, "severity": severity, "meta": {"per_dataset": per_dataset, "max_obs": max_obs,
                                                        "group": group, "temporal_signal": False}}
