"""T63 tests: model registry."""
import json

import pytest

from ai.registry import Registry, RegistryError, main


def metrics(tmp_path, name="fusion_eval_metrics.json", synthetic=False, f1=0.7):
    p = tmp_path / "results" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({
        "metrics": {"macro_f1": f1, "roc_auc_ovr": 0.9, "ece_15": 0.05, "accuracy": 0.8},
        "synthetic": synthetic, "model_config": {"dim": 256, "depth": 4},
        "git_commit": "abc", "latency": [{"device": "cpu", "p95_ms": 40}],
        "data": {"datasets": ["sen1floods11"], "manifest_sha256": {"sen1floods11": "f00"}},
    }), encoding="utf-8")
    return p


def ckpt(tmp_path, content=b"weights-1", name="ck1.pt"):
    p = tmp_path / "checkpoints" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content)
    return p


@pytest.fixture
def reg(tmp_path):
    return Registry(tmp_path / "results/registry.json")


def test_register_records_provenance(reg, tmp_path):
    e = reg.register("fusion", ckpt(tmp_path), metrics(tmp_path))
    assert e["version"] == 1 and e["stage"] == "candidate" and not e["synthetic"]
    assert e["git_commit"] == "abc" and e["manifest_sha256"] == {"sen1floods11": "f00"}
    assert e["metrics"]["macro_f1"] == 0.7 and len(e["config_hash"]) == 16
    assert e["checkpoint"] == "../checkpoints/ck1.pt"           # relative to registry folder
    assert e["metrics_file"] == "fusion_eval_metrics.json"
    assert json.loads(reg.path.read_text(encoding="utf-8"))["models"][0]["version"] == 1


def test_versions_increment_and_register_is_idempotent(reg, tmp_path):
    m = metrics(tmp_path)
    e1 = reg.register("fusion", ckpt(tmp_path), m)
    again = reg.register("fusion", ckpt(tmp_path), m)
    assert again["version"] == 1 and len(reg.entries()) == 1
    e2 = reg.register("fusion", ckpt(tmp_path, b"weights-2", "ck2.pt"), m)
    other = reg.register("encoder_hs", ckpt(tmp_path, b"enc", "enc.pt"), m)
    assert (e1["version"], e2["version"], other["version"]) == (1, 2, 1)


def test_promote_single_production_and_resolve(reg, tmp_path):
    m = metrics(tmp_path)
    reg.register("fusion", ckpt(tmp_path), m, promote=True)
    reg.register("fusion", ckpt(tmp_path, b"w2", "ck2.pt"), m)
    with pytest.raises(RegistryError):
        reg.get("encoder")
    assert reg.get("fusion")["version"] == 1
    reg.promote("fusion", 2)
    stages = {e["version"]: e["stage"] for e in reg.entries("fusion")}
    assert stages == {1: "archived", 2: "production"}
    path, e = reg.resolve("fusion")
    assert path.read_bytes() == b"w2" and e["version"] == 2
    assert reg.get("fusion", "latest")["version"] == 2 and reg.get("fusion", 1)["version"] == 1
    assert reg.verify() == []


def test_synthetic_refused_unless_allowed_and_never_promoted(reg, tmp_path):
    syn = metrics(tmp_path, synthetic=True)
    with pytest.raises(RegistryError, match="synthetic"):
        reg.register("fusion", ckpt(tmp_path), syn)
    smoke = metrics(tmp_path, name="fusion_smoke_metrics.json")   # name alone marks it
    with pytest.raises(RegistryError):
        reg.register("fusion", ckpt(tmp_path), smoke)
    e = reg.register("fusion", ckpt(tmp_path), syn, allow_synthetic=True)
    assert e["synthetic"]
    with pytest.raises(RegistryError):
        reg.promote("fusion", 1)
    with pytest.raises(RegistryError):
        reg.register("fusion", ckpt(tmp_path, b"x", "x.pt"), syn, allow_synthetic=True, promote=True)
    with pytest.raises(RegistryError, match="no production"):
        reg.get("fusion")


def test_tampered_checkpoint_detected(reg, tmp_path):
    ck = ckpt(tmp_path)
    reg.register("fusion", ck, metrics(tmp_path), promote=True)
    ck.write_bytes(b"tampered")
    with pytest.raises(RegistryError, match="changed"):
        reg.resolve("fusion")
    assert any("mismatch" in p for p in reg.verify())
    ck.unlink()
    assert any("missing" in p for p in reg.verify())


def test_bad_inputs(reg, tmp_path):
    with pytest.raises(RegistryError):
        reg.register("f", tmp_path / "nope.pt", metrics(tmp_path))
    bad = tmp_path / "results/bad_metrics.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(RegistryError, match="JSON"):
        reg.register("f", ckpt(tmp_path), bad)
    bad.write_text("{}", encoding="utf-8")
    with pytest.raises(RegistryError, match="metrics"):
        reg.register("f", ckpt(tmp_path), bad)
    assert not reg.path.exists()                                 # nothing written on failure


def test_cli(tmp_path, capsys):
    r = str(tmp_path / "results/registry.json")
    assert main(["--registry", r, "register", "--name", "fusion", "--checkpoint", str(ckpt(tmp_path)),
                 "--metrics", str(metrics(tmp_path)), "--promote"]) == 0
    assert main(["--registry", r, "list"]) == 0
    assert "production" in capsys.readouterr().out
    assert main(["--registry", r, "show", "--name", "fusion"]) == 0
    assert json.loads(capsys.readouterr().out)["version"] == 1
    assert main(["--registry", r, "verify"]) == 0
    assert main(["--registry", r, "promote", "--name", "fusion", "--version", "9"]) == 1


def test_companions_recorded_and_verified(reg, tmp_path):
    enc = ckpt(tmp_path, b"encoder", "enc.pt")
    e = reg.register("fusion", ckpt(tmp_path), metrics(tmp_path), promote=True, companions={"encoder": enc})
    assert e["companions"]["encoder"]["path"] == "../checkpoints/enc.pt"
    assert reg.companion_path(e, "encoder").read_bytes() == b"encoder"
    reg.resolve("fusion")
    enc.write_bytes(b"other")
    with pytest.raises(RegistryError, match="companion"):
        reg.resolve("fusion")
    assert any("companion" in p for p in reg.verify())
    with pytest.raises(RegistryError):
        reg.register("fusion", ckpt(tmp_path, b"w3", "c3.pt"), metrics(tmp_path), companions={"x": tmp_path / "no"})
