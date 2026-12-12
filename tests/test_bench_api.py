"""T67: latency benchmark through the API (smoke size)."""
import json

import pytest

pytest.importorskip("torch")

from api.bench import main, scenarios  # noqa: E402

pytestmark = pytest.mark.torch


def test_smoke_benchmark_writes_metrics(tmp_path):
    out = tmp_path / "lat.json"
    res = main(["--smoke", "--passes", "3", "--out", str(out)])
    saved = json.loads(out.read_text())
    assert saved == json.loads(json.dumps(res))
    assert saved["weights"] == "untrained" and "accuracy is not measured" in saved["note"]
    sc = saved["scenarios"]
    assert set(sc) == {"mock_3obs", "real_features_8", "real_ms_tile_1", "real_hs_tile_1", "real_tiles_8", "fallback_text"}
    for name, s in sc.items():
        assert s["request_ms"]["n"] == 5 and s["request_ms"]["p50"] <= s["request_ms"]["p95"] <= s["request_ms"]["max"]
        assert 0 < s["predictor_ms"]["p50"] <= s["request_ms"]["p50"]   # predictor time is part of the request
    # real scenarios are answered by the model, text-only falls back
    assert all(sc[n]["fallback_rate"] == 0 for n in sc if n.startswith("real"))
    assert sc["fallback_text"]["fallback_rate"] == 1
    assert saved["model"]["mock"] is False and saved["model"]["mc_passes"] == 3


def test_requests_are_distinct_so_cache_never_hits():
    for make in scenarios(8).values():
        assert make(0) != make(1)
