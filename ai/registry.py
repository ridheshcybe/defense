"""Model registry (T63, spec section 5.5): `results/registry.json`.

One entry per registered checkpoint: name, version (1, 2, ... per name), config hash, git
commit, dataset manifest hashes, checkpoint path + sha256, metrics file + headline metrics,
synthetic flag, and stage (`candidate` | `production` | `archived`). At most one production
version per name; T65 serves `resolve(name)` = the production version.

Rules:
- the metrics file must exist and be valid; synthetic runs are refused unless
  `allow_synthetic=True`, and a synthetic entry can never be promoted to production;
- registering the same checkpoint bytes twice returns the existing entry (idempotent);
- writes are atomic (tmp file + rename), so a crash never leaves half a registry.

    python -m ai.registry list
    python -m ai.registry register --name fusion --checkpoint ck.pt --metrics results/fusion_eval_metrics.json [--promote]
    python -m ai.registry promote --name fusion --version 2
    python -m ai.registry show --name fusion [--version 2]
    python -m ai.registry verify
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_PATH = Path("results/registry.json")
HEADLINE = ("macro_f1", "roc_auc_ovr", "ece_15", "accuracy")


class RegistryError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def config_hash(config: dict) -> str:
    return hashlib.sha256(json.dumps(config, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _rel(p: Path, base: Path) -> str:
    try:
        return Path(os.path.relpath(Path(p).resolve(), base.resolve())).as_posix()
    except ValueError:  # different drive on Windows
        return Path(p).resolve().as_posix()


class Registry:
    def __init__(self, path: Path | str = DEFAULT_PATH):
        self.path = Path(path)
        self.base = self.path.parent

    # ------------------------------------------------------------ io
    def load(self) -> dict:
        if not self.path.exists():
            return {"schema": 1, "models": []}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def entries(self, name: str | None = None) -> list[dict]:
        return [e for e in self.load()["models"] if name is None or e["name"] == name]

    # ------------------------------------------------------------ write
    def register(self, name: str, checkpoint: Path | str, metrics_file: Path | str, *,
                 allow_synthetic: bool = False, promote: bool = False, notes: str = "",
                 companions: dict[str, Path | str] | None = None) -> dict:
        """`companions`: other files the model needs at serving time (e.g. the encoder
        checkpoint for a fusion model); stored with their sha256 and verified like the
        checkpoint itself."""
        checkpoint, metrics_file = Path(checkpoint), Path(metrics_file)
        if not checkpoint.exists():
            raise RegistryError(f"checkpoint not found: {checkpoint}")
        if not metrics_file.exists():
            raise RegistryError(f"metrics file not found: {metrics_file}")
        try:
            metrics = json.loads(metrics_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise RegistryError(f"metrics file is not JSON: {e}") from e
        if "metrics" not in metrics:
            raise RegistryError("metrics file has no 'metrics' section (expected ai.evaluate output)")
        synthetic = bool(metrics.get("synthetic", False)) or "smoke" in metrics_file.name
        if synthetic and not allow_synthetic:
            raise RegistryError("synthetic/smoke metrics: refused (pass allow_synthetic for pipeline checks)")
        if synthetic and promote:
            raise RegistryError("a synthetic model can never be promoted to production")

        data = self.load()
        ck_sha = sha256_file(checkpoint)
        for e in data["models"]:
            if e["name"] == name and e["checkpoint_sha256"] == ck_sha:
                if promote and e["stage"] != "production":
                    return self.promote(name, e["version"])
                return e

        comp = {}
        for role, cp in (companions or {}).items():
            cp = Path(cp)
            if not cp.exists():
                raise RegistryError(f"companion {role} not found: {cp}")
            comp[role] = {"path": _rel(cp, self.base), "sha256": sha256_file(cp)}
        mine = [e["version"] for e in data["models"] if e["name"] == name]
        data_info = metrics.get("data", {}) or {}
        entry = {
            "name": name,
            "version": max(mine, default=0) + 1,
            "stage": "candidate",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "config_hash": config_hash(metrics.get("model_config", {})),
            "model_config": metrics.get("model_config", {}),
            "git_commit": metrics.get("git_commit", "unknown"),
            "datasets": data_info.get("datasets", []),
            "manifest_sha256": data_info.get("manifest_sha256", {}),
            "checkpoint": _rel(checkpoint, self.base),
            "checkpoint_sha256": ck_sha,
            "metrics_file": _rel(metrics_file, self.base),
            "metrics": {k: metrics["metrics"].get(k) for k in HEADLINE},
            "latency": metrics.get("latency", []),
            "synthetic": synthetic,
            "companions": comp,
            "notes": notes,
        }
        data["models"].append(entry)
        self._save(data)
        return self.promote(name, entry["version"]) if promote else entry

    def promote(self, name: str, version: int) -> dict:
        data = self.load()
        target = next((e for e in data["models"] if e["name"] == name and e["version"] == version), None)
        if target is None:
            raise RegistryError(f"{name} v{version} not registered")
        if target["synthetic"]:
            raise RegistryError("a synthetic model can never be promoted to production")
        for e in data["models"]:
            if e["name"] == name and e["stage"] == "production":
                e["stage"] = "archived"
        target["stage"] = "production"
        target["promoted_at"] = datetime.now(timezone.utc).isoformat()
        self._save(data)
        return target

    # ------------------------------------------------------------ read
    def get(self, name: str, version: int | str = "production") -> dict:
        es = self.entries(name)
        if not es:
            raise RegistryError(f"no model named {name!r}")
        if version == "production":
            prod = [e for e in es if e["stage"] == "production"]
            if not prod:
                raise RegistryError(f"{name} has no production version")
            return prod[0]
        if version == "latest":
            return max(es, key=lambda e: e["version"])
        for e in es:
            if e["version"] == int(version):
                return e
        raise RegistryError(f"{name} v{version} not registered")

    def checkpoint_path(self, entry: dict) -> Path:
        p = Path(entry["checkpoint"])
        return p if p.is_absolute() else self.base / p

    def resolve(self, name: str, version: int | str = "production", verify: bool = True) -> tuple[Path, dict]:
        """Checkpoint path for serving (T65). Verifies the bytes (checkpoint and companions)
        match the registered hashes."""
        e = self.get(name, version)
        p = self.checkpoint_path(e)
        if verify:
            if not p.exists():
                raise RegistryError(f"checkpoint missing: {p}")
            if sha256_file(p) != e["checkpoint_sha256"]:
                raise RegistryError(f"checkpoint changed since registration: {p}")
            for role, c in e.get("companions", {}).items():
                cp = self.companion_path(e, role)
                if not cp.exists() or sha256_file(cp) != c["sha256"]:
                    raise RegistryError(f"companion {role} missing or changed: {cp}")
        return p, e

    def companion_path(self, entry: dict, role: str) -> Path:
        p = Path(entry["companions"][role]["path"])
        return p if p.is_absolute() else self.base / p

    def verify(self) -> list[str]:
        problems = []
        for e in self.entries():
            p = self.checkpoint_path(e)
            tag = f"{e['name']} v{e['version']}"
            if not p.exists():
                problems.append(f"{tag}: checkpoint missing ({p})")
            elif sha256_file(p) != e["checkpoint_sha256"]:
                problems.append(f"{tag}: checkpoint hash mismatch")
            for role, c in e.get("companions", {}).items():
                cp = self.companion_path(e, role)
                if not cp.exists() or sha256_file(cp) != c["sha256"]:
                    problems.append(f"{tag}: companion {role} missing or changed")
            m = self.base / e["metrics_file"]
            if not m.exists():
                problems.append(f"{tag}: metrics file missing ({m})")
        names = {e["name"] for e in self.entries()}
        for n in names:
            if sum(e["stage"] == "production" for e in self.entries(n)) > 1:
                problems.append(f"{n}: more than one production version")
        return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ai.registry")
    ap.add_argument("--registry", default=str(DEFAULT_PATH))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("verify")
    r = sub.add_parser("register")
    r.add_argument("--name", required=True)
    r.add_argument("--checkpoint", required=True)
    r.add_argument("--metrics", required=True)
    r.add_argument("--promote", action="store_true")
    r.add_argument("--allow-synthetic", action="store_true")
    r.add_argument("--notes", default="")
    p = sub.add_parser("promote")
    p.add_argument("--name", required=True)
    p.add_argument("--version", type=int, required=True)
    s = sub.add_parser("show")
    s.add_argument("--name", required=True)
    s.add_argument("--version", default="production")
    a = ap.parse_args(argv)
    reg = Registry(a.registry)
    try:
        if a.cmd == "list":
            for e in reg.entries():
                m = e["metrics"]
                print(f"{e['name']:12} v{e['version']:<3} {e['stage']:10} F1={m.get('macro_f1')} "
                      f"ECE={m.get('ece_15')} {'SYNTHETIC' if e['synthetic'] else ''}")
        elif a.cmd == "register":
            e = reg.register(a.name, a.checkpoint, a.metrics, allow_synthetic=a.allow_synthetic,
                             promote=a.promote, notes=a.notes)
            print(f"registered {e['name']} v{e['version']} ({e['stage']})")
        elif a.cmd == "promote":
            e = reg.promote(a.name, a.version)
            print(f"{e['name']} v{e['version']} -> production")
        elif a.cmd == "show":
            print(json.dumps(reg.get(a.name, a.version), indent=2))
        elif a.cmd == "verify":
            problems = reg.verify()
            print("\n".join(problems) or "registry OK")
            return 1 if problems else 0
    except RegistryError as e:
        print(f"error: {e}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
