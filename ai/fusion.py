"""Fusion transformer with temporal decay (T60, spec section 5.2).

Tokens = [CLS] + one token per observation: embedding + modality embedding + time embedding.
Time t is the observation's age in days relative to the query time (CLS has t = 0).
The attention logit between query i and key j gets a bias

    -lambda_{m_j} * |t_i - t_j|,   lambda_m = softplus(raw_m) >= 0, learned per modality,

so stale observations count less, at a per-modality rate (news goes stale faster than a
hyperspectral scene). `decay=False` removes the bias (ablation in T62).
"""
from __future__ import annotations

import math

import torch
import torch.nn.functional as F
from torch import nn

from ai import EMBED_DIM, MODALITIES
from ai.encoders import sinusoidal

CLS_MODALITY = len(MODALITIES)  # extra modality index reserved for [CLS]


class DecayAttention(nn.Module):
    def __init__(self, dim: int, heads: int, dropout: float):
        super().__init__()
        assert dim % heads == 0
        self.h, self.dk = heads, dim // heads
        self.qkv = nn.Linear(dim, dim * 3)
        self.out = nn.Linear(dim, dim)
        self.drop = nn.Dropout(dropout)

    def forward(self, x, bias, key_mask):
        B, N, D = x.shape
        q, k, v = self.qkv(x).view(B, N, 3, self.h, self.dk).permute(2, 0, 3, 1, 4)
        logits = q @ k.transpose(-1, -2) / math.sqrt(self.dk)        # (B, h, N, N)
        logits = logits + bias.unsqueeze(1)
        logits = logits.masked_fill(~key_mask[:, None, None, :], float("-inf"))
        attn = torch.softmax(logits, dim=-1)
        y = (self.drop(attn) @ v).transpose(1, 2).reshape(B, N, D)
        return self.out(y), attn


class FusionLayer(nn.Module):
    def __init__(self, dim: int, heads: int, dropout: float):
        super().__init__()
        self.n1, self.n2 = nn.LayerNorm(dim), nn.LayerNorm(dim)
        self.attn = DecayAttention(dim, heads, dropout)
        self.mlp = nn.Sequential(nn.Linear(dim, dim * 4), nn.GELU(), nn.Dropout(dropout), nn.Linear(dim * 4, dim))
        self.drop = nn.Dropout(dropout)

    def forward(self, x, bias, key_mask):
        a, w = self.attn(self.n1(x), bias, key_mask)
        x = x + self.drop(a)
        return x + self.drop(self.mlp(self.n2(x))), w


class FusionTransformer(nn.Module):
    """forward(emb (B,N,d), modality (B,N) long, age_days (B,N) float, mask (B,N) bool)
    -> dict(cls (B,d), attn (B,N) CLS->observation weights of the last layer, lambdas (M,))."""

    def __init__(self, dim: int = EMBED_DIM, depth: int = 4, heads: int = 8, dropout: float = 0.1,
                 decay: bool = True, init_lambda: float = 0.1, time_scale: float = 1.0):
        super().__init__()
        self.dim, self.decay, self.time_scale = dim, decay, time_scale
        self.cls = nn.Parameter(torch.zeros(1, 1, dim))
        self.mod_emb = nn.Embedding(len(MODALITIES) + 1, dim)
        self.time_proj = nn.Linear(dim, dim)
        # softplus^-1(init_lambda), one per real modality
        raw = math.log(math.expm1(init_lambda))
        self.raw_lambda = nn.Parameter(torch.full((len(MODALITIES),), raw))
        self.layers = nn.ModuleList(FusionLayer(dim, heads, dropout) for _ in range(depth))
        self.norm = nn.LayerNorm(dim)

    def lambdas(self) -> torch.Tensor:
        return F.softplus(self.raw_lambda)

    def decay_bias(self, modality: torch.Tensor, t: torch.Tensor) -> torch.Tensor:
        """(B, N+1) modality/time incl. CLS -> (B, N+1, N+1) additive attention bias."""
        if not self.decay:
            return torch.zeros(t.shape[0], t.shape[1], t.shape[1], device=t.device)
        lam = torch.cat([self.lambdas(), self.lambdas().new_zeros(1)])[modality]   # CLS key: 0
        return -lam[:, None, :] * (t[:, :, None] - t[:, None, :]).abs()

    def forward(self, emb, modality, age_days, mask=None):
        B, N, _ = emb.shape
        if mask is None:
            mask = torch.ones(B, N, dtype=torch.bool, device=emb.device)
        t = torch.cat([age_days.new_zeros(B, 1), age_days.float()], 1)
        mod = torch.cat([modality.new_full((B, 1), CLS_MODALITY), modality], 1)
        x = torch.cat([self.cls.expand(B, -1, -1), emb], 1)
        x = x + self.mod_emb(mod) + self.time_proj(sinusoidal(t / self.time_scale, self.dim))
        key_mask = torch.cat([mask.new_ones(B, 1), mask], 1)
        bias = self.decay_bias(mod, t)
        attn = None
        for layer in self.layers:
            x, attn = layer(x, bias, key_mask)
        cls = self.norm(x[:, 0])
        return {"cls": cls, "attn": attn.mean(1)[:, 0, 1:], "lambdas": self.lambdas()}


def modality_weights(attn: torch.Tensor, modality: torch.Tensor, mask: torch.Tensor) -> list[dict]:
    """CLS attention summed per modality, renormalised over valid observations: the
    `weights` field of the API response."""
    out = []
    for b in range(attn.shape[0]):
        w: dict[str, float] = {}
        valid = mask[b]
        total = float(attn[b][valid].sum()) or 1.0
        for a, m in zip(attn[b][valid].tolist(), modality[b][valid].tolist()):
            w[MODALITIES[m]] = w.get(MODALITIES[m], 0.0) + a / total
        out.append(w)
    return out
