import io
from datetime import datetime, timedelta, timezone

import numpy as np
from PIL import Image

from pipeline import quality
from pipeline.collect import main as collect_main
from pipeline.collect import run
from pipeline.manifest import Manifest
from pipeline.records import AOIRef, Record

NOW = datetime(2026, 12, 12, tzinfo=timezone.utc)


def rec(**kw):
    base = dict(source="t", modality="MS", aoi_id="a", captured_at=NOW - timedelta(days=1), uri="u", sha256="abc")
    return Record(**{**base, **kw})


def jpeg(arr):
    buf = io.BytesIO()
    Image.fromarray(arr.astype(np.uint8)).save(buf, "JPEG")
    return buf.getvalue()


def test_cloud_cover_and_timestamp():
    assert quality.check(rec(meta={"cloud_cover": 10}), now=NOW)["passed"]
    assert not quality.check(rec(meta={"cloud_cover": 95}), now=NOW)["checks"]["cloud_cover"]["ok"]
    assert not quality.check(rec(captured_at=NOW + timedelta(days=2)), now=NOW)["passed"]
    assert not quality.check(rec(captured_at=datetime(2010, 1, 1, tzinfo=timezone.utc)), now=NOW)["passed"]


def test_duplicates():
    assert not quality.check(rec(), seen_hashes={"abc"}, now=NOW)["checks"]["unique"]["ok"]


def test_image_dark_and_blurry():
    rng = np.random.default_rng(0)
    good = rng.integers(40, 220, size=(64, 64, 3))
    dark = np.full((64, 64, 3), 5)
    assert quality.check(rec(modality="RGB"), image_bytes=jpeg(good), now=NOW)["passed"]
    q = quality.check(rec(modality="RGB"), image_bytes=jpeg(dark), now=NOW)
    assert not q["checks"]["brightness"]["ok"] and not q["checks"]["sharpness"]["ok"]
    assert not quality.check(rec(modality="RGB"), image_bytes=b"notanimage", now=NOW)["passed"]


def test_text_rules():
    ok = rec(modality="TXT", meta={"text": "Residents report a large algal bloom along the shoreline this morning."})
    short = rec(modality="TXT", meta={"text": "fire"})
    other = rec(modality="TXT", meta={"text": "Жители сообщают о большом цветении водорослей у берега сегодня утром."})
    assert quality.check(ok, now=NOW)["passed"]
    assert not quality.check(short, now=NOW)["checks"]["length"]["ok"]
    assert not quality.check(other, now=NOW)["checks"]["language"]["ok"]


def test_cube_rules():
    cube = np.random.default_rng(0).random((10, 8, 8)).astype(np.float32)
    assert quality.check_cube(cube)["passed"]
    cube[:3] = 0.0  # 3/10 constant bands
    assert not quality.check_cube(cube)["checks"]["bad_band_fraction"]["ok"]


def test_manifest_append_only_dedup(tmp_path):
    m = Manifest(tmp_path / "manifest.csv")
    assert m.append([rec(sha256="h1"), rec(sha256="h2")]) == 2
    assert m.append([rec(sha256="h2"), rec(sha256="h3")]) == 1
    assert [r["sha256"] for r in m.rows()] == ["h1", "h2", "h3"]


def test_run_all_sources_dry(tmp_path):
    aoi = AOIRef("aoi_0001", "Lake Maggiore shoreline", (8.45, 45.8, 8.75, 46.1))
    start, end = datetime(2026, 12, 1, tzinfo=timezone.utc), datetime(2026, 12, 12, tzinfo=timezone.utc)
    total = 0
    for src in ("satellite", "news"):
        recs, added = run(src, aoi, start, end, dry_run=True, raw_root=tmp_path)
        total += added
        assert all("passed" in r.quality for r in recs)
    sat = [r for r in Manifest(tmp_path / "manifest.csv").rows() if r["modality"] == "MS"]
    assert {r["quality_passed"] for r in sat} == {"True", "False"}  # 12% cloud passes, 92% fails
    # re-running adds nothing (dedup + write-once raw store)
    assert run("satellite", aoi, start, end, dry_run=True, raw_root=tmp_path)[1] == 0
    assert total == 3


def test_cli_dry_run(tmp_path, capsys):
    rc = collect_main(["--source", "webcam", "--aoi-id", "aoi_0001", "--bbox", "8.45", "45.8", "8.75", "46.1",
                       "--dry-run", "--raw-root", str(tmp_path), "--config", str(tmp_path / "none.yaml")])
    assert rc == 0
    assert "1 new" in capsys.readouterr().out
