"""Live demo of the whole system (prototype for showing people).

`python -m api.demo prepare` builds everything the demo needs in data/demo/ (git-ignored):
- a small fusion model trained in seconds on SYNTHETIC events (ai.synthetic), with
  temperature scaling and an evaluation file, registered in data/demo/registry.json as a
  *synthetic* candidate. The app shows it with the red "synthetic data" badge: it
  demonstrates the mechanics, it is not a result;
- scenarios.json: ready-made prediction requests that show what the system does (fresh
  satellite evidence -> confident alert; the same evidence when stale -> uncertain; only
  camera/news -> no alert).

The served app picks these up through environment variables (see `demo_env()`), and
exposes GET /api/demo/scenarios and POST /api/demo/reset when SENTINEL_DEMO_SCENARIOS is set.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

DEMO_DIR = Path("data/demo")
DIM, PASSES = 64, 20
TASK_SEED = 1234                 # fixes the synthetic class prototypes (ai.synthetic)

# Each scenario: observations as (modality, hours_ago, carries_signal). Signal = the
# synthetic class direction, which the model only trusts on fresh HS/MS observations.
SCENARIOS = [
    {"id": "flood_fresh", "aoi_id": "aoi_0002", "type": "flood",
     "title": "Flood: two fresh satellite passes",
     "story": "Two multispectral images from the last two days over the river corridor show the flood signal. "
              "Expect a confident flood alert that is pushed live to every view.",
     "obs": [("MS", 20, True), ("MS", 44, True), ("RGB", 3, False)]},
    {"id": "bloom_hs", "aoi_id": "aoi_0001", "type": "algal_bloom",
     "title": "Algal bloom: hyperspectral scene",
     "story": "A fresh hyperspectral scene over the lake plus a webcam frame. Expect an algal-bloom alert; "
              "the evidence panel shows the hyperspectral image carried the decision.",
     "obs": [("HS", 30, True), ("RGB", 2, False)]},
    {"id": "fire_multi", "aoi_id": "aoi_0003", "type": "wildfire",
     "title": "Wildfire: satellites agree",
     "story": "Hyperspectral and multispectral observations from the last two days point to fire, plus a news "
              "snippet. Expect a wildfire alert that carries an uncertainty warning: the signal is weaker, and the "
              "warning tells the responder to check before acting.",
     "obs": [("HS", 10, True), ("MS", 26, True), ("TXT", 5, False)]},
    {"id": "stale", "aoi_id": "aoi_0002", "type": "flood",
     "title": "Same flood signal, but three weeks old",
     "story": "The same kind of flood signal, but the images are 20 days old. The model has learned that old "
              "satellite evidence alone can mislead, so expect a near-random guess, maximum uncertainty "
              "('Highly uncertain') and no alert.",
     "obs": [("MS", 480, True), ("MS", 500, True)]},
    {"id": "noise_only", "aoi_id": "aoi_0001", "type": None,
     "title": "Only camera and news, no satellite",
     "story": "A webcam frame, a video clip and a news snippet, no satellite image. In the demo task these carry "
              "no reliable signal, so expect a near-random guess, maximum uncertainty and no alert.",
     "obs": [("RGB", 1, False), ("TXT", 2, False), ("VID", 1, False)]},
]


def _prototypes(dim: int = DIM):
    import torch
    from ai import INCIDENT_TYPES
    protos = torch.randn(len(INCIDENT_TYPES), dim, generator=torch.Generator().manual_seed(TASK_SEED))
    return protos / protos.norm(dim=1, keepdim=True)


def scenario_features(seed: int = 7, dim: int = DIM, signal: float = 3.0) -> list[dict]:
    """Scenarios with embedding vectors (same recipe as ai.synthetic: noise + signal * prototype)."""
    import torch
    from ai import INCIDENT_TYPES
    protos, g = _prototypes(dim), torch.Generator().manual_seed(seed)
    out = []
    for s in SCENARIOS:
        obs = []
        for mod, hours, has_signal in s["obs"]:
            v = torch.randn(dim, generator=g)
            if has_signal:
                v = v + signal * protos[INCIDENT_TYPES.index(s["type"])]
            obs.append({"modality": mod, "hours_ago": hours, "features": [round(float(x), 4) for x in v]})
        out.append({k: s[k] for k in ("id", "aoi_id", "type", "title", "story")} | {"observations": obs})
    return out


def demo_events(n: int, seed: int, stale_frac: float = 0.3, signal: float = 3.0) -> dict:
    """ai.synthetic events, plus a share whose only satellite evidence is stale.

    ai.synthetic always gives each event one fresh informative observation, so a model never
    sees "old evidence only". For `stale_frac` of the events this moves that observation to
    4-30 days old and points it at a random class (like every stale observation in
    ai.synthetic), so the model learns that stale evidence alone is unreliable."""
    import torch
    from ai.synthetic import make_events
    ev = make_events(n, dim=DIM, seed=seed, task_seed=TASK_SEED, signal=signal)
    g = torch.Generator().manual_seed(seed + 99)
    protos = _prototypes()
    pick = torch.rand(n, generator=g) < stale_frac
    k = int(pick.sum())
    wrong = torch.randint(0, len(protos), (k,), generator=g)
    ev["emb"][pick, 0] += signal * (protos[wrong] - protos[ev["type"][pick]])
    ev["age"][pick, 0] = 4.0 + torch.rand(k, generator=g) * 26.0
    # other fresh informative observations of these events would still carry the true class
    informative = (ev["modality"] <= 1) & (ev["age"] <= 3.0)       # HS = 0, MS = 1
    ev["mask"][pick] &= ~informative[pick]
    ev["mask"][:, 0] = True
    return ev


def train_demo_model(steps: int = 600, seed: int = 0):
    import torch
    from ai.evaluate import subset
    from ai.heads import heads_loss
    from ai.model import FusionClassifier
    torch.manual_seed(seed)
    tr, va, te = (demo_events(n, seed=seed + i) for i, n in enumerate((4096, 512, 512)))
    model = FusionClassifier(dim=DIM, depth=2, heads=4, dropout=0.1)
    opt = torch.optim.AdamW(model.parameters(), lr=2e-3, weight_decay=0.01)
    model.train()
    for _ in range(steps):
        b = subset(tr, torch.randint(0, len(tr["type"]), (128,)))
        loss, _ = heads_loss(model(b), b["type"], b["severity"], samples=4)
        opt.zero_grad()
        loss.backward()
        opt.step()
    return model.eval(), va, te


def prepare(out: Path = DEMO_DIR, steps: int = 600, log=print) -> Path:
    import torch
    from ai import evaluate as ev
    from ai.registry import Registry
    out.mkdir(parents=True, exist_ok=True)
    log("training the synthetic demo model (CPU, about a minute)...")
    model, va, te = train_demo_model(steps)
    temperature = ev.fit_temperature(ev.eval_logits(model, va), va["type"])
    ck = out / "fusion_demo.pt"
    torch.save({"model": model.state_dict(), "config": model.config, "temperature": temperature,
                "data": {"datasets": ["synthetic"], "synthetic": True}}, ck)
    res = ev.evaluate(model, te, temperature, passes=PASSES, ablations=False, latency_runs=0,
                      prior=torch.bincount(va["type"], minlength=7))
    res.update({"job": "fusion_demo", "synthetic": True, "note": "synthetic demo model, not a result"})
    metrics = out / "fusion_demo_metrics.json"
    metrics.write_text(json.dumps(res, indent=2), encoding="utf-8")
    reg_path = out / "registry.json"
    reg_path.unlink(missing_ok=True)
    Registry(reg_path).register("fusion-demo", ck, metrics, allow_synthetic=True, promote=False,
                                notes="synthetic demo model for the live prototype")
    (out / "scenarios.json").write_text(json.dumps(scenario_features(), indent=2), encoding="utf-8")
    log(f"demo ready in {out} (synthetic test macro-F1 {res['metrics']['macro_f1']:.2f}, T={temperature:.2f})")
    return out


def demo_env(out: Path = DEMO_DIR) -> dict[str, str]:
    """Environment for `uvicorn api.main:app` to serve the demo."""
    out = out.resolve()
    return {"SENTINEL_REGISTRY": str(out / "registry.json"), "SENTINEL_MODEL_NAME": "fusion-demo",
            "SENTINEL_MODEL_VERSION": "1", "SENTINEL_DEMO_SCENARIOS": str(out / "scenarios.json")}


def load_scenarios(path: str | Path, now: datetime | None = None) -> list[dict]:
    """Scenario file -> request bodies with captured_at relative to `now`."""
    now = now or datetime.now(timezone.utc)
    out = []
    for s in json.loads(Path(path).read_text(encoding="utf-8")):
        obs = [{"modality": o["modality"], "features": o["features"],
                "captured_at": (now - timedelta(hours=o["hours_ago"])).isoformat()} for o in s["observations"]]
        out.append({k: s[k] for k in ("id", "title", "story", "type")} |
                   {"request": {"aoi_id": s["aoi_id"], "observations": obs},
                    "summary": [{"modality": o["modality"], "hours_ago": o["hours_ago"]} for o in s["observations"]]})
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m api.demo")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare", help="train the synthetic demo model and write scenarios")
    p.add_argument("--out", default=str(DEMO_DIR))
    p.add_argument("--steps", type=int, default=600)
    e = sub.add_parser("env", help="print the environment variables for the demo API")
    e.add_argument("--out", default=str(DEMO_DIR))
    e.add_argument("--powershell", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "prepare":
        prepare(Path(a.out), a.steps)
    else:
        for k, v in demo_env(Path(a.out)).items():
            print(f"$env:{k} = '{v}'" if a.powershell else f"{k}={v}")


if __name__ == "__main__":
    main()
