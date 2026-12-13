"""Colab job T37: encoder pre-training (+ embedding export for T38).

    python -m ai.train --config configs/train_encoder.yaml --resume
    python -m ai.train --config configs/train_encoder_smoke.yaml --resume      # CPU smoke

One shared SpectralSpatialEncoder is trained on every processed dataset at once:
- per-dataset segmentation head (label spaces differ: land cover, flood, fire, marine);
- shared masked-band reconstruction head (self-supervised; works for any band count).
Each step draws one batch from one dataset (datasets differ in band count), chosen with
probability proportional to its train size.

Resume is exact: the batch of step s is a pure function of (seed, s), and checkpoints hold
model, optimizer, scheduler, AMP scaler, step, epoch and all RNG states. A checkpoint is
written every `ckpt_every` steps (atomic: tmp file + rename; `latest.pt` + the last
`keep` step files). `max_hours` / `max_steps_per_session` end a session cleanly with a
checkpoint, so Colab disconnects or the 12 h limit only cost a re-run ("Run all").

Outputs: `<checkpoint_dir>/{latest.pt, step_*.pt, encoder_final.pt}`, the metrics JSON
(`out.metrics`), and per dataset/split embedding files `<embeddings_dir>/<ds>_<split>.pt`
({emb float16 (N, d), sample_id, label, scene_id}) for T38.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
import yaml
from torch import nn
from torch.utils.data import DataLoader, Dataset, Sampler

from ai.data import TileDataset
from ai.encoders import SpectralSpatialEncoder, mask_bands, recon_target

DEFAULTS = {
    "encoder": {"dim": 256, "patch": 8, "depth": 4, "heads": 8, "dropout": 0.1,
                "spectral_channels": 8, "spectral_bins": 16},
    "train": {"steps": None, "epochs": 20, "batch_size": 32, "lr": 3e-4, "weight_decay": 0.05,
              "warmup_steps": 500, "mask_ratio": 0.3, "recon_weight": 1.0, "recon_bins": 16,
              "num_workers": 2, "amp": True, "ckpt_every": 500, "keep": 2, "eval_every": 1000,
              "eval_batches": 50, "seed": 0, "max_hours": 10.0, "max_steps_per_session": None,
              "device": "auto"},
}


# ------------------------------------------------------------------ config

def load_config(path: Path | str) -> dict:
    cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    for section, vals in DEFAULTS.items():
        cfg[section] = {**vals, **(cfg.get(section) or {})}
    return cfg


def git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return "unknown"


# ------------------------------------------------------------------ data

class MultiTiles(Dataset):
    """Global index = offset[ds] + local index. Items carry their dataset id."""

    def __init__(self, sets: dict[str, TileDataset]):
        self.names = list(sets)
        self.sets = [sets[n] for n in self.names]
        self.sizes = [len(s) for s in self.sets]
        self.offsets = np.cumsum([0] + self.sizes[:-1]).tolist()

    def __len__(self):
        return sum(self.sizes)

    def __getitem__(self, g: int) -> dict:
        d = max(i for i, o in enumerate(self.offsets) if o <= g)
        item = self.sets[d][g - self.offsets[d]]
        return {"x": item["x"], "y": item["y"], "ds": d}


class StepBatchSampler(Sampler):
    """Yields the batch for every step from `start` to `total`; batch(step) depends only on
    (seed, step), so resuming at any step reproduces the uninterrupted run."""

    def __init__(self, sizes: list[int], offsets: list[int], batch_size: int, seed: int, start: int, total: int):
        self.sizes, self.offsets, self.bs, self.seed = sizes, offsets, batch_size, seed
        self.start, self.total = start, total
        self.p = np.array(sizes, dtype=float) / sum(sizes)

    def batch(self, step: int) -> list[int]:
        rng = np.random.default_rng([self.seed, step])
        d = int(rng.choice(len(self.sizes), p=self.p))
        idx = rng.choice(self.sizes[d], size=self.bs, replace=self.sizes[d] < self.bs)
        return [self.offsets[d] + int(i) for i in idx]

    def __iter__(self):
        for s in range(self.start, self.total):
            yield self.batch(s)

    def __len__(self):
        return self.total - self.start


def collate(items: list[dict]) -> dict:
    return {"x": torch.stack([i["x"] for i in items]), "y": torch.stack([i["y"] for i in items]),
            "ds": items[0]["ds"]}


def augment(x: torch.Tensor, y: torch.Tensor, gen: torch.Generator):
    """Batch-level rot90 / flip from a per-step generator (deterministic on resume)."""
    k = int(torch.randint(4, (1,), generator=gen))
    x, y = torch.rot90(x, k, (2, 3)), torch.rot90(y, k, (1, 2))
    if torch.rand(1, generator=gen) < 0.5:
        x, y = x.flip(3), y.flip(2)
    return x.contiguous(), y.contiguous()


# ------------------------------------------------------------------ model

class MultiPretrain(nn.Module):
    def __init__(self, num_classes: dict[str, int], encoder_cfg: dict, recon_bins: int):
        super().__init__()
        self.encoder = SpectralSpatialEncoder(**encoder_cfg)
        d, p = self.encoder.dim, self.encoder.patch
        self.names = list(num_classes)
        self.seg = nn.ModuleDict({n: nn.Conv2d(d, k * p * p, 1) for n, k in num_classes.items()})
        self.recon = nn.Conv2d(d, recon_bins * p * p, 1)
        self.recon_bins = recon_bins

    def forward(self, x: torch.Tensor, ds: str) -> dict:
        emb, tok, hw = self.encoder.features(x)
        g = tok.transpose(1, 2).reshape(tok.shape[0], -1, *hw)
        p = self.encoder.patch
        return {"embedding": emb, "seg": F.pixel_shuffle(self.seg[ds](g), p),
                "recon": F.pixel_shuffle(self.recon(g), p)}


def losses(out, x, y, bins, recon_weight):
    rec = F.mse_loss(out["recon"].float(), recon_target(x, bins))
    # a label outside the head's range (e.g. a class missed when counting) is ignored, never a
    # CUDA device-side assert that kills the whole session
    y = y.masked_fill((y < 0) | (y >= out["seg"].shape[1]), -1)
    seg = F.cross_entropy(out["seg"].float(), y, ignore_index=-1) if (y >= 0).any() else rec.new_zeros(())
    return seg + recon_weight * rec, seg, rec


# ------------------------------------------------------------------ checkpointing

def fingerprint(cfg: dict, sections: tuple[str, ...]) -> str:
    """Hash of the config sections that define *what* is trained (not session limits)."""
    import hashlib
    sub = {s: cfg.get(s) for s in sections}
    return hashlib.sha256(json.dumps(sub, sort_keys=True, default=str).encode()).hexdigest()[:16]


def check_resume(state: dict | None, fp: str, ckdir: Path) -> None:
    if state is not None and state.get("fingerprint") not in (None, fp):
        raise RuntimeError(f"{ckdir}/latest.pt was made with a different config (fingerprint "
                           f"{state.get('fingerprint')} != {fp}); use a new checkpoint_dir or delete it")


def rng_state() -> dict:
    st = {"torch": torch.get_rng_state(), "numpy": np.random.get_state(), "python": random.getstate()}
    if torch.cuda.is_available():
        st["cuda"] = torch.cuda.get_rng_state_all()
    return st


def set_rng_state(st: dict) -> None:
    torch.set_rng_state(st["torch"])
    np.random.set_state(st["numpy"])
    random.setstate(st["python"])
    if "cuda" in st and torch.cuda.is_available():
        torch.cuda.set_rng_state_all(st["cuda"])


def atomic_save(obj, path: Path) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    torch.save(obj, tmp)
    tmp.replace(path)


def save_checkpoint(ckdir: Path, state: dict, step: int, keep: int) -> None:
    ckdir.mkdir(parents=True, exist_ok=True)
    atomic_save(state, ckdir / f"step_{step:08d}.pt")
    atomic_save(state, ckdir / "latest.pt")
    old = sorted(ckdir.glob("step_*.pt"))[:-keep] if keep else []
    for p in old:
        p.unlink(missing_ok=True)


# ------------------------------------------------------------------ evaluation

@torch.no_grad()
def evaluate(model, sets: dict[str, TileDataset], num_classes, cfg, device, amp_dtype) -> dict:
    model.eval()
    res = {}
    t = cfg["train"]
    for name, ds in sets.items():
        if len(ds) == 0:
            continue
        dl = DataLoader(ds, batch_size=t["batch_size"], shuffle=False, num_workers=0)
        k = num_classes[name]
        conf = torch.zeros(k, k, dtype=torch.long)
        rec_sum, n = 0.0, 0
        for i, b in enumerate(dl):
            if i >= t["eval_batches"]:
                break
            x, y = b["x"].to(device), b["y"].to(device)
            with torch.autocast(device.type, dtype=amp_dtype, enabled=amp_dtype is not None):
                out = model(x, name)
            rec_sum += float(F.mse_loss(out["recon"].float(), recon_target(x, model.recon_bins))) * len(x)
            n += len(x)
            pred = out["seg"].argmax(1)
            v = (y >= 0) & (y < k)
            conf += torch.bincount((y[v] * k + pred[v]).cpu(), minlength=k * k).view(k, k)
        tp = conf.diag().float()
        union = conf.sum(0) + conf.sum(1) - conf.diag()
        present = conf.sum(1) > 0
        iou = torch.where(union > 0, tp / union.clamp_min(1), torch.zeros_like(tp))
        res[name] = {"tiles": n, "recon_mse": rec_sum / max(n, 1),
                     "pixel_acc": float(tp.sum() / conf.sum().clamp_min(1)),
                     "miou": float(iou[present].mean()) if present.any() else None,
                     # predict the most frequent class everywhere (EXPERIMENTS.md H1 baseline)
                     "majority_miou": (float(conf.sum(1).max() / conf.sum().clamp_min(1)) / int(present.sum())
                                       if present.any() else None),
                     "iou_per_class": [float(v) if p else None for v, p in zip(iou, present)]}
    model.train()
    return res


# ------------------------------------------------------------------ embeddings

@torch.no_grad()
def export_embeddings(encoder: SpectralSpatialEncoder, root: Path, datasets: list[str], out_dir: Path,
                      device, batch_size: int = 64, num_classes: dict[str, int] | None = None) -> list[str]:
    """`<out_dir>/<ds>_<split>.pt` per dataset/split; existing files are skipped (resumable).

    Besides the embedding, each tile stores `class_hist` (N, K): labelled-pixel counts per
    class, so T38 can call a tile positive when a rare class (fire, water) covers enough
    pixels, instead of relying on the tile's majority label."""
    out_dir.mkdir(parents=True, exist_ok=True)
    encoder.eval().to(device)
    written = []
    for name in datasets:
        for split in ("train", "val", "test"):
            path = out_dir / f"{name}_{split}.pt"
            if path.exists():
                continue
            ds = TileDataset(root / name, split=split)
            if len(ds) == 0:
                continue
            k = (num_classes or {}).get(name) or ds.num_classes()
            embs, hists = [], []
            for b in DataLoader(ds, batch_size=batch_size, num_workers=0):
                embs.append(encoder(b["x"].to(device)).float().cpu().half())
                y = b["y"]
                valid = (y >= 0) & (y < k)
                hists.append(torch.stack([torch.bincount(yy[v], minlength=k) for yy, v in zip(y, valid)]))
            atomic_save({"emb": torch.cat(embs), "class_hist": torch.cat(hists),
                         "sample_id": [r["sample_id"] for r in ds.rows],
                         "label": torch.tensor([int(r["label"]) for r in ds.rows]),
                         "scene_id": [r.get("scene_id", "") for r in ds.rows], "dataset": name,
                         "split": split, "modality": ds.rows[0].get("modality", "MS")}, path)
            written.append(path.name)
    return written


# ------------------------------------------------------------------ main loop

def dataset_provenance(root: Path, datasets: list[str]) -> dict:
    out = {}
    for n in datasets:
        p = root / n / "stats.json"
        if p.exists():
            s = json.loads(p.read_text(encoding="utf-8"))
            out[n] = s.get("manifest_sha256")
    return out


def pick_device(name: str) -> torch.device:
    if name == "auto":
        return torch.device("cuda" if torch.cuda.is_available() else "cpu")
    return torch.device(name)


def train(cfg: dict, resume: bool = True, log=print) -> dict:
    t, out = cfg["train"], cfg["out"]
    root = Path(cfg["data"]["processed_root"])
    names = list(cfg["data"]["datasets"])
    missing = [n for n in names if not (root / n / "manifest.csv").exists()]
    if missing:
        log(f"skipping datasets without processed tiles: {missing}")
        names = [n for n in names if n not in missing]
    if not names:
        raise RuntimeError(f"no processed datasets under {root}; run the T52 preprocess job first")

    device = pick_device(t["device"])
    amp_dtype = None
    if t["amp"] and device.type == "cuda":
        amp_dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    ckdir = Path(out["checkpoint_dir"])
    latest = ckdir / "latest.pt"
    state = torch.load(latest, map_location="cpu", weights_only=False) if resume and latest.exists() else None
    # data.num_classes is left out: a checkpoint keeps its own class counts, so adding it to a
    # config must not invalidate an existing run
    fp = fingerprint({**cfg, "data": {k: v for k, v in cfg["data"].items() if k != "num_classes"},
                      "train": {k: t[k] for k in ("steps", "epochs", "batch_size", "lr", "seed",
                                                         "mask_ratio", "recon_bins")}},
                     ("data", "encoder", "train"))
    check_resume(state, fp, ckdir)

    train_sets = {n: TileDataset(root / n, split="train") for n in names}
    known = cfg["data"].get("num_classes") or {}   # from the dataset definitions; scanning tiles can miss rare classes
    num_classes = state["num_classes"] if state else {n: int(known.get(n) or max(1, train_sets[n].num_classes()))
                                                      for n in names}
    log(f"datasets {names}, classes {num_classes}, train tiles {[len(train_sets[n]) for n in names]}")
    multi = MultiTiles(train_sets)
    steps_per_epoch = max(1, math.ceil(len(multi) / t["batch_size"]))
    total = int(t["steps"] or t["epochs"] * steps_per_epoch)

    torch.manual_seed(t["seed"])
    model = MultiPretrain(num_classes, cfg["encoder"], t["recon_bins"]).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=t["lr"], weight_decay=t["weight_decay"])
    warm = t["warmup_steps"]
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: min(1.0, (s + 1) / max(1, warm)) * 0.5 * (1 + math.cos(math.pi * min(1.0, s / max(1, total)))))
    scaler = torch.amp.GradScaler(device.type, enabled=amp_dtype == torch.float16)
    start, history, elapsed_prev = 0, [], 0.0
    if state:
        model.load_state_dict(state["model"])
        opt.load_state_dict(state["optimizer"])
        sched.load_state_dict(state["scheduler"])
        scaler.load_state_dict(state["scaler"])
        set_rng_state(state["rng"])
        start, history, elapsed_prev = state["step"], state["history"], state.get("elapsed_s", 0.0)
        log(f"resumed from step {start}/{total}")

    def snapshot(step):
        return {"model": model.state_dict(), "optimizer": opt.state_dict(), "scheduler": sched.state_dict(),
                "scaler": scaler.state_dict(), "rng": rng_state(), "step": step,
                "epoch": step / steps_per_epoch, "num_classes": num_classes, "datasets": names,
                "config": cfg, "history": history, "elapsed_s": elapsed_prev + time.time() - t0,
                "fingerprint": fp}

    sampler = StepBatchSampler(multi.sizes, multi.offsets, t["batch_size"], t["seed"], start, total)
    dl = DataLoader(multi, batch_sampler=sampler, collate_fn=collate, num_workers=t["num_workers"],
                    persistent_workers=False, pin_memory=device.type == "cuda",
                    # own generator: creating the iterator must not consume the global RNG,
                    # otherwise a resumed run's dropout/masking stream would shift by one draw
                    generator=torch.Generator().manual_seed(t["seed"]))
    t0 = time.time()
    session_cap = t["max_steps_per_session"]
    step = start
    model.train()
    for batch in dl:
        if (session_cap and step - start >= session_cap) or (time.time() - t0) / 3600 > t["max_hours"]:
            log(f"session limit reached at step {step}; checkpointing, re-run to continue")
            break
        gen = torch.Generator().manual_seed(t["seed"] * 1_000_003 + step)
        x, y = augment(batch["x"], batch["y"], gen)
        x, y = x.to(device, non_blocking=True), y.to(device, non_blocking=True)
        name = names[batch["ds"]]
        xm, _ = mask_bands(x, t["mask_ratio"])
        with torch.autocast(device.type, dtype=amp_dtype, enabled=amp_dtype is not None):
            o = model(xm, name)
        loss, seg, rec = losses(o, x, y, t["recon_bins"], t["recon_weight"])
        opt.zero_grad(set_to_none=True)
        scaler.scale(loss).backward()
        scaler.unscale_(opt)
        nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        scaler.step(opt)
        scaler.update()
        sched.step()
        step += 1
        if step % 50 == 0 or step == total:
            log(f"step {step}/{total} {name} loss={loss.item():.4f} seg={seg.item():.4f} rec={rec.item():.4f}")
        if t["eval_every"] and step % t["eval_every"] == 0:
            val = {n: TileDataset(root / n, split="val") for n in names}
            history.append({"step": step, "val": evaluate(model, val, num_classes, cfg, device, amp_dtype)})
        if step % t["ckpt_every"] == 0 and step < total:
            save_checkpoint(ckdir, snapshot(step), step, t["keep"])
    save_checkpoint(ckdir, snapshot(step), step, t["keep"])

    finished = step >= total
    result = {"job": cfg.get("job", "train_encoder"), "finished": finished, "step": step, "total_steps": total,
              "synthetic": bool(cfg.get("synthetic", False)), "datasets": names, "skipped_datasets": missing,
              "num_classes": num_classes, "device": str(device), "amp": str(amp_dtype),
              "git_commit": git_commit(), "updated_at": datetime.now(timezone.utc).isoformat(),
              "data": {"datasets": names, "manifest_sha256": dataset_provenance(root, names),
                       "synthetic": bool(cfg.get("synthetic", False))},
              "config": cfg, "history": history}
    if finished:
        val = {n: TileDataset(root / n, split="val") for n in names}
        test = {n: TileDataset(root / n, split="test") for n in names}
        result["val"] = evaluate(model, val, num_classes, cfg, device, amp_dtype)
        result["test"] = evaluate(model, test, num_classes, cfg, device, amp_dtype)
        atomic_save({"encoder": model.encoder.state_dict(), "encoder_config": cfg["encoder"],
                     "datasets": names, "step": step, "data": result["data"]}, ckdir / "encoder_final.pt")
        if out.get("embeddings_dir"):
            result["embeddings"] = export_embeddings(model.encoder, root, names, Path(out["embeddings_dir"]),
                                                     device, t["batch_size"], num_classes)
    mp = Path(out["metrics"])
    mp.parent.mkdir(parents=True, exist_ok=True)
    mp.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ai.train")
    ap.add_argument("--config", required=True)
    ap.add_argument("--resume", action="store_true", help="continue from <checkpoint_dir>/latest.pt if present")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    if cfg.get("smoke_preprocess"):  # CPU smoke: build synthetic tiles if missing
        from pipeline import preprocess as pp
        root = Path(cfg["data"]["processed_root"])
        pcfg = pp.load_config(Path(cfg["smoke_preprocess"]))
        if not (root / pcfg.dataset / "manifest.csv").exists():
            pp.run(pcfg, None, root, overwrite=True)
    res = train(cfg, resume=a.resume)
    print(json.dumps({k: res.get(k) for k in ("finished", "step", "total_steps", "datasets", "device")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
