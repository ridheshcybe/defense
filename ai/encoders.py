"""Per-modality encoders (T58 HS/MS, T59 RGB/VID/TXT). Each maps one observation to a
d = 256 embedding (spec section 5).

HS and MS share `SpectralSpatialEncoder`: it is band-count agnostic (a 1-D spectral conv
followed by adaptive pooling over the band axis), so Sentinel-2 (13 or 11 bands), Sen2Fire
(13) and AVIRIS (200+) cubes all feed the same weights.
"""
from __future__ import annotations

import hashlib
import math

import torch
import torch.nn.functional as F
from torch import nn

from ai import EMBED_DIM


# ------------------------------------------------------------------ HS / MS (T58)

class SpectralSpatialEncoder(nn.Module):
    """(B, C, H, W) cube -> embedding (B, d) and token grid (B, N, d).

    1. spectral stem: Conv3d with kernel (k, 1, 1) slides along the band axis of every
       pixel, then AdaptiveAvgPool3d fixes the spectral length -> band-count agnostic;
    2. spatial stem: 3x3 conv, then a patch-embedding conv (patch p) -> tokens;
    3. small transformer over [CLS] + patch tokens with interpolated 2-D position embeddings.
    """

    def __init__(self, dim: int = EMBED_DIM, spectral_channels: int = 8, spectral_bins: int = 16,
                 spectral_kernel: int = 7, patch: int = 8, depth: int = 4, heads: int = 8,
                 dropout: float = 0.1, pos_grid: int = 16):
        super().__init__()
        self.dim, self.patch = dim, patch
        self.spectral = nn.Sequential(
            nn.Conv3d(1, spectral_channels, (spectral_kernel, 1, 1), padding=(spectral_kernel // 2, 0, 0)),
            nn.GELU(),
        )
        self.spectral_pool = nn.AdaptiveAvgPool3d((spectral_bins, None, None))
        feat = spectral_channels * spectral_bins
        self.spatial = nn.Sequential(nn.Conv2d(feat, dim, 3, padding=1), nn.BatchNorm2d(dim), nn.GELU())
        self.to_tokens = nn.Conv2d(dim, dim, patch, stride=patch)
        self.cls = nn.Parameter(torch.zeros(1, 1, dim))
        self.pos = nn.Parameter(torch.zeros(1, dim, pos_grid, pos_grid))
        nn.init.trunc_normal_(self.pos, std=0.02)
        layer = nn.TransformerEncoderLayer(dim, heads, dim * 4, dropout, batch_first=True,
                                           norm_first=True, activation="gelu")
        self.transformer = nn.TransformerEncoder(layer, depth, enable_nested_tensor=False)
        self.norm = nn.LayerNorm(dim)

    def features(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor, tuple[int, int]]:
        B, C, H, W = x.shape
        if H % self.patch or W % self.patch:
            raise ValueError(f"tile {H}x{W} not divisible by patch {self.patch}")
        s = self.spectral(x.unsqueeze(1))                       # (B, sc, C, H, W)
        s = self.spectral_pool(s).flatten(1, 2)                 # (B, sc*bins, H, W)
        g = self.to_tokens(self.spatial(s))                     # (B, d, h, w)
        h, w = g.shape[-2:]
        pos = F.interpolate(self.pos, size=(h, w), mode="bilinear", align_corners=False)
        tok = (g + pos).flatten(2).transpose(1, 2)              # (B, N, d)
        tok = torch.cat([self.cls.expand(B, -1, -1), tok], 1)
        tok = self.norm(self.transformer(tok))
        return tok[:, 0], tok[:, 1:], (h, w)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.features(x)[0]


class EncoderPretrainModel(nn.Module):
    """Encoder + pre-training heads (spec section 5, "supervised land-cover +
    self-supervised masked band reconstruction").

    - seg head: per-pixel class logits from the token grid (land-cover / incident masks);
    - recon head: reconstructs the values of randomly masked bands per pixel, predicted at
      the spectral-bin resolution so it works for any band count.
    """

    def __init__(self, num_classes: int, encoder: SpectralSpatialEncoder | None = None, recon_bins: int = 16):
        super().__init__()
        self.encoder = encoder or SpectralSpatialEncoder()
        d, p = self.encoder.dim, self.encoder.patch
        self.recon_bins = recon_bins
        self.seg = nn.Conv2d(d, num_classes * p * p, 1)
        self.recon = nn.Conv2d(d, recon_bins * p * p, 1)
        self.num_classes = num_classes

    def _grid(self, tok, hw):
        B, N, d = tok.shape
        return tok.transpose(1, 2).reshape(B, d, *hw)

    def forward(self, x: torch.Tensor) -> dict:
        emb, tok, hw = self.encoder.features(x)
        g = self._grid(tok, hw)
        p = self.encoder.patch
        seg = F.pixel_shuffle(self.seg(g), p)                   # (B, K, H, W)
        rec = F.pixel_shuffle(self.recon(g), p)                 # (B, bins, H, W)
        return {"embedding": emb, "seg": seg, "recon": rec}


def mask_bands(x: torch.Tensor, ratio: float, generator: torch.Generator | None = None):
    """Zero a random subset of bands per sample. Returns (masked_x, band_mask (B, C) bool)."""
    B, C = x.shape[:2]
    k = max(1, int(round(C * ratio)))
    scores = torch.rand(B, C, generator=generator, device=x.device)
    idx = scores.topk(k, dim=1).indices
    m = torch.zeros(B, C, dtype=torch.bool, device=x.device).scatter_(1, idx, True)
    return x.masked_fill(m[:, :, None, None], 0.0), m


def recon_target(x: torch.Tensor, bins: int) -> torch.Tensor:
    """Original spectrum pooled to `bins` (B, bins, H, W): what the recon head predicts."""
    B, C, H, W = x.shape
    t = x.permute(0, 2, 3, 1).reshape(-1, 1, C)
    t = F.adaptive_avg_pool1d(t, bins)
    return t.reshape(B, H, W, bins).permute(0, 3, 1, 2)


def pretrain_loss(out: dict, x: torch.Tensor, y: torch.Tensor | None, bins: int,
                  ignore_index: int = -1, recon_weight: float = 1.0) -> tuple[torch.Tensor, dict]:
    parts = {}
    loss = torch.zeros((), device=x.device)
    if y is not None and (y != ignore_index).any():
        parts["seg"] = F.cross_entropy(out["seg"], y.long(), ignore_index=ignore_index)
        loss = loss + parts["seg"]
    parts["recon"] = F.mse_loss(out["recon"], recon_target(x, bins))
    loss = loss + recon_weight * parts["recon"]
    return loss, {k: float(v.detach()) for k, v in parts.items()}


# ------------------------------------------------------------------ RGB / VID (T59)

class _Block(nn.Module):
    def __init__(self, cin: int, cout: int, stride: int):
        super().__init__()
        self.c1 = nn.Conv2d(cin, cout, 3, stride, 1, bias=False)
        self.b1 = nn.BatchNorm2d(cout)
        self.c2 = nn.Conv2d(cout, cout, 3, 1, 1, bias=False)
        self.b2 = nn.BatchNorm2d(cout)
        self.skip = (nn.Sequential(nn.Conv2d(cin, cout, 1, stride, bias=False), nn.BatchNorm2d(cout))
                     if stride != 1 or cin != cout else nn.Identity())

    def forward(self, x):
        return F.relu(self.b2(self.c2(F.relu(self.b1(self.c1(x))))) + self.skip(x))


class RGBEncoder(nn.Module):
    """ResNet-18-class CNN (2-2-2-2 basic blocks) -> d. Written out to avoid a torchvision
    dependency; `width` scales channels (64 = ResNet-18 widths)."""

    def __init__(self, dim: int = EMBED_DIM, width: int = 64, in_ch: int = 3):
        super().__init__()
        w = [width, width * 2, width * 4, width * 8]
        self.stem = nn.Sequential(nn.Conv2d(in_ch, w[0], 7, 2, 3, bias=False), nn.BatchNorm2d(w[0]),
                                  nn.ReLU(), nn.MaxPool2d(3, 2, 1))
        layers, cin = [], w[0]
        for i, c in enumerate(w):
            layers += [_Block(cin, c, 1 if i == 0 else 2), _Block(c, c, 1)]
            cin = c
        self.layers = nn.Sequential(*layers)
        self.proj = nn.Linear(cin, dim)

    def forward(self, x: torch.Tensor) -> torch.Tensor:          # (B, 3, H, W)
        return self.proj(self.layers(self.stem(x)).mean((2, 3)))


class VideoEncoder(nn.Module):
    """Frame encoder (shared RGBEncoder) + attention pooling over time. (B, T, 3, H, W) -> d.
    `frame_mask` (B, T) True = valid frame, so clips of different length can be batched."""

    def __init__(self, dim: int = EMBED_DIM, frame_encoder: RGBEncoder | None = None, width: int = 64):
        super().__init__()
        self.frames = frame_encoder or RGBEncoder(dim, width)
        self.time = nn.Linear(1, dim)
        self.score = nn.Sequential(nn.Linear(dim, dim // 2), nn.Tanh(), nn.Linear(dim // 2, 1))

    def forward(self, x: torch.Tensor, frame_mask: torch.Tensor | None = None) -> torch.Tensor:
        B, T = x.shape[:2]
        f = self.frames(x.flatten(0, 1)).view(B, T, -1)
        t = torch.linspace(0, 1, T, device=x.device).view(1, T, 1)
        f = f + self.time(t)
        s = self.score(f).squeeze(-1)
        if frame_mask is not None:
            s = s.masked_fill(~frame_mask, float("-inf"))
        a = torch.softmax(s, dim=1).unsqueeze(-1)
        return (a * f).sum(1)


# ------------------------------------------------------------------ TXT (T59)

class HashingTextEmbedder:
    """Offline, deterministic stand-in for a sentence-embedding model: signed feature hashing
    of word unigrams + bigrams + char trigrams, L2-normalised. No downloads, so tests and the
    CPU fallback always work. On Colab `SentenceTransformerEmbedder` is used instead."""

    def __init__(self, dim: int = 384):
        self.dim = dim

    def _feats(self, text: str):
        words = text.lower().split()
        yield from words
        yield from (f"{a} {b}" for a, b in zip(words, words[1:]))
        t = f" {text.lower()} "
        yield from (t[i:i + 3] for i in range(len(t) - 2))

    def __call__(self, texts: list[str]) -> torch.Tensor:
        out = torch.zeros(len(texts), self.dim)
        for i, text in enumerate(texts):
            for f in self._feats(text):
                h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "little")
                out[i, h % self.dim] += 1.0 if (h >> 63) & 1 else -1.0
        return F.normalize(out, dim=1)


class SentenceTransformerEmbedder:
    """Frozen sentence-transformers model (Colab). Imported lazily."""

    def __init__(self, name: str = "sentence-transformers/all-MiniLM-L6-v2", device: str = "cpu"):
        from sentence_transformers import SentenceTransformer  # optional dependency
        self.model = SentenceTransformer(name, device=device)
        self.dim = self.model.get_sentence_embedding_dimension()

    @torch.no_grad()
    def __call__(self, texts: list[str]) -> torch.Tensor:
        return self.model.encode(texts, convert_to_tensor=True, normalize_embeddings=True).float().cpu()


class TextEncoder(nn.Module):
    """Frozen embedder + trainable linear projection to d (spec section 5)."""

    def __init__(self, dim: int = EMBED_DIM, embedder=None):
        super().__init__()
        self.embedder = embedder or HashingTextEmbedder()
        self.proj = nn.Sequential(nn.Linear(self.embedder.dim, dim), nn.GELU(), nn.Linear(dim, dim))

    def forward(self, texts: list[str]) -> torch.Tensor:
        with torch.no_grad():
            e = self.embedder(texts)
        return self.proj(e.to(self.proj[0].weight.device))


def count_params(m: nn.Module) -> int:
    return sum(p.numel() for p in m.parameters() if p.requires_grad)


def sinusoidal(t: torch.Tensor, dim: int) -> torch.Tensor:
    """Sinusoidal embedding of a real-valued time (days). (...,) -> (..., dim)."""
    half = dim // 2
    freqs = torch.exp(-math.log(10000.0) * torch.arange(half, device=t.device) / half)
    a = t.unsqueeze(-1) * freqs
    return torch.cat([a.sin(), a.cos()], -1)
