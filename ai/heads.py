"""Incident, severity and uncertainty heads + calibration (T61, spec section 5.3).

- type head: logits over INCIDENT_TYPES;
- severity head: ordinal (CORAL: K-1 cumulative logits sharing one weight vector, so
  P(sev > k) is monotone in k by construction);
- aleatoric head: per-sample log-variance of the type logits (heteroscedastic
  classification, Kendall & Gal 2017): training averages the softmax over noisy logits;
- epistemic: MC dropout, T = 20 passes, mutual information between prediction and weights;
- calibration: post-hoc temperature scaling fitted on the validation split.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import torch
import torch.nn.functional as F
from torch import nn

from ai import EMBED_DIM, INCIDENT_TYPES, NUM_SEVERITY


class IncidentHeads(nn.Module):
    def __init__(self, dim: int = EMBED_DIM, num_types: int = len(INCIDENT_TYPES),
                 num_severity: int = NUM_SEVERITY, dropout: float = 0.1):
        super().__init__()
        self.trunk = nn.Sequential(nn.Linear(dim, dim), nn.GELU(), nn.Dropout(dropout))
        self.type_head = nn.Linear(dim, num_types)
        self.sev_w = nn.Linear(dim, 1, bias=False)
        self.sev_b = nn.Parameter(torch.linspace(1, -1, num_severity - 1))   # K-1 thresholds
        self.logvar = nn.Linear(dim, 1)

    def forward(self, z: torch.Tensor) -> dict:
        h = self.trunk(z)
        return {"type_logits": self.type_head(h),
                "sev_logits": self.sev_w(h) + self.sev_b,                     # (B, K-1)
                "logvar": self.logvar(h).squeeze(-1).clamp(-10, 5)}


def severity_from_logits(sev_logits: torch.Tensor) -> torch.Tensor:
    """Expected class index from CORAL logits: sum_k P(sev > k)."""
    return torch.sigmoid(sev_logits).sum(-1)


def coral_targets(sev: torch.Tensor, k: int) -> torch.Tensor:
    return (sev.unsqueeze(-1) > torch.arange(k, device=sev.device)).float()


def heteroscedastic_nll(logits, logvar, target, samples: int = 10, generator=None):
    """-log mean_s softmax(logits + sigma * eps_s)[target]."""
    sigma = (0.5 * logvar).exp().unsqueeze(-1)
    eps = torch.randn((samples,) + logits.shape, device=logits.device, generator=generator)
    logp = torch.log_softmax(logits.unsqueeze(0) + sigma.unsqueeze(0) * eps, -1)     # (S, B, C)
    lp = logp.gather(-1, target.view(1, -1, 1).expand(samples, -1, 1)).squeeze(-1)
    return -(torch.logsumexp(lp, 0) - math.log(samples)).mean()


def heads_loss(out: dict, type_t: torch.Tensor, sev_t: torch.Tensor | None = None,
               sev_weight: float = 0.5, samples: int = 10) -> tuple[torch.Tensor, dict]:
    parts = {"type": heteroscedastic_nll(out["type_logits"], out["logvar"], type_t, samples)}
    loss = parts["type"]
    if sev_t is not None:
        valid = sev_t >= 0
        if valid.any():
            k = out["sev_logits"].shape[-1]
            parts["severity"] = F.binary_cross_entropy_with_logits(
                out["sev_logits"][valid], coral_targets(sev_t[valid], k))
            loss = loss + sev_weight * parts["severity"]
    return loss, {k: float(v.detach()) for k, v in parts.items()}


# ---------------------------------------------------------------- MC dropout

@dataclass
class Prediction:
    probs: torch.Tensor        # (B, C) calibrated mean probabilities
    severity: torch.Tensor     # (B,) expected severity 0..K-1
    epistemic: torch.Tensor    # (B,) mutual information, normalised to 0..1
    aleatoric: torch.Tensor    # (B,) expected entropy, normalised to 0..1
    total: torch.Tensor        # (B,) predictive entropy, normalised to 0..1


def _entropy(p: torch.Tensor) -> torch.Tensor:
    return -(p * p.clamp_min(1e-12).log()).sum(-1)


def enable_dropout(model: nn.Module) -> None:
    """Dropout on, everything else (BatchNorm) in eval mode."""
    model.eval()
    for m in model.modules():
        if isinstance(m, nn.Dropout):
            m.train()


@torch.no_grad()
def mc_predict(forward, passes: int = 20, temperature: float = 1.0, model: nn.Module | None = None) -> Prediction:
    """`forward()` -> heads output dict. Runs it `passes` times with dropout active.

    total = H[E p] = aleatoric E[H p] + epistemic (mutual information); all divided by
    log(C) so they lie in [0, 1] like the API contract's uncertainty fields.
    """
    if model is not None:
        enable_dropout(model)
    probs, sevs = [], []
    for _ in range(passes):
        out = forward()
        probs.append(torch.softmax(out["type_logits"] / temperature, -1))
        sevs.append(severity_from_logits(out["sev_logits"]))
    if model is not None:
        model.eval()
    P = torch.stack(probs)                            # (T, B, C)
    mean = P.mean(0)
    norm = math.log(P.shape[-1])
    total = _entropy(mean) / norm
    aleatoric = _entropy(P).mean(0) / norm
    epistemic = (total - aleatoric).clamp_min(0)
    return Prediction(mean, torch.stack(sevs).mean(0), epistemic, aleatoric, total)


# ---------------------------------------------------------------- calibration

def fit_temperature(logits: torch.Tensor, labels: torch.Tensor, max_iter: int = 200) -> float:
    """Temperature T > 0 minimising validation NLL of softmax(logits / T)."""
    log_t = torch.zeros(1, requires_grad=True)
    opt = torch.optim.LBFGS([log_t], lr=0.1, max_iter=max_iter, line_search_fn="strong_wolfe")
    logits, labels = logits.detach().float(), labels.long()

    def closure():
        opt.zero_grad()
        loss = F.cross_entropy(logits / log_t.exp(), labels)
        loss.backward()
        return loss
    opt.step(closure)
    return float(log_t.detach().exp().clamp(0.05, 20.0))


def ece(probs: torch.Tensor, labels: torch.Tensor, bins: int = 15) -> float:
    """Expected calibration error with equal-width confidence bins (spec: 15 bins)."""
    conf, pred = probs.max(-1)
    correct = (pred == labels).float()
    edges = torch.linspace(0, 1, bins + 1)
    total = torch.zeros(())
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (conf > lo) & (conf <= hi)
        if m.any():
            total += m.float().mean() * (conf[m].mean() - correct[m].mean()).abs()
    return float(total)
