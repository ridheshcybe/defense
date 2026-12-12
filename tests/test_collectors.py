from datetime import datetime, timedelta, timezone

import pytest

from pipeline.collectors import NewsCollector, SatelliteCollector, WebcamCollector
from pipeline.records import AOIRef, ImmutableRawError, RawStore

AOI = AOIRef(id="aoi_0001", name="Lake Maggiore shoreline (demo)", bbox=(8.45, 45.80, 8.75, 46.10))
START = datetime(2026, 12, 1, tzinfo=timezone.utc)
END = datetime(2026, 12, 12, tzinfo=timezone.utc)


@pytest.fixture
def store(tmp_path):
    return RawStore(tmp_path / "raw")


def test_raw_store_is_write_once(store):
    p, d = store.write("a/b.txt", b"hello")
    assert store.write("a/b.txt", b"hello") == (p, d)  # same bytes: no-op
    with pytest.raises(ImmutableRawError):
        store.write("a/b.txt", b"changed")


def test_satellite_dry_run(store):
    recs = SatelliteCollector(store, dry_run=True).collect(AOI, START, END)
    assert len(recs) == 2
    r = recs[0]
    assert r.modality == "MS" and r.dry_run and r.meta["cloud_cover"] == 12.4
    assert "red" in r.meta["bands"] and r.sha256 and (store.root / "sentinel2/aoi_0001").exists()


def test_satellite_live_request_shape(store):
    seen = {}

    def fake_fetch(url, data=None, headers=None):
        import json
        seen["url"], seen["body"] = url, json.loads(data)
        return b'{"features": []}'

    SatelliteCollector(store, dry_run=False, fetch=fake_fetch, config={"max_cloud": 30}).collect(AOI, START, END)
    assert seen["url"].endswith("/v1/search")
    assert seen["body"]["bbox"] == list(AOI.bbox)
    assert seen["body"]["query"]["eo:cloud_cover"]["lt"] == 30
    assert seen["body"]["datetime"].startswith("2026-12-01T00:00:00Z/")


def test_webcam_dry_run(store):
    recs = WebcamCollector(store, dry_run=True).collect(AOI, START, END)
    assert len(recs) == 1 and recs[0].modality == "RGB" and recs[0].bytes > 1000


def test_webcam_uses_configured_cameras(store):
    cfg = {"webcams": [{"id": "cam1", "aoi_id": "aoi_0001", "url": "https://example.invalid/c.jpg"},
                       {"id": "cam2", "aoi_id": "other", "url": "https://example.invalid/d.jpg"}]}
    now = datetime.now(timezone.utc)
    recs = WebcamCollector(store, dry_run=False, fetch=lambda url: b"\xff\xd8jpegbytes", config=cfg).collect(
        AOI, now - timedelta(hours=1), now + timedelta(hours=1))
    assert [r.source for r in recs] == ["webcam:cam1"]


def test_news_filters_by_aoi_incident_and_window(store):
    recs = NewsCollector(store, dry_run=True).collect(AOI, START, END)
    assert [r.meta["title"] for r in recs] == ["Algal bloom spreads along Maggiore shoreline"]
    assert recs[0].modality == "TXT" and "green water" in recs[0].meta["text"]
