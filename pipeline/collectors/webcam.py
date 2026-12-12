"""Public webcam still collector.

Webcams come from config (configs/webcams.yaml), each:
  {id, aoi_id, url, lat, lon, licence}
Only cameras whose licence allows storage should be listed (the user decides; see BLOCKED
items in CHECKPOINT). Dry-run uses a generated fixture image.
"""
from __future__ import annotations

import io
from datetime import datetime, timezone

from pipeline.collectors.base import FIXTURES, Collector
from pipeline.records import AOIRef, Record


def fixture_image() -> bytes:
    p = FIXTURES / "webcam.jpg"
    if p.exists():
        return p.read_bytes()
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (320, 240), (110, 150, 200))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 150, 320, 240), fill=(60, 110, 60))
    d.ellipse((240, 20, 290, 70), fill=(250, 230, 120))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


class WebcamCollector(Collector):
    name = "webcam"

    def cameras(self, aoi: AOIRef) -> list[dict]:
        cams = self.config.get("webcams", [])
        if self.dry_run and not cams:
            cams = [{"id": "fixture-cam", "aoi_id": aoi.id, "url": "fixture://webcam.jpg", "licence": "fixture"}]
        return [c for c in cams if c.get("aoi_id") == aoi.id]

    def collect(self, aoi: AOIRef, start: datetime, end: datetime) -> list[Record]:
        now = datetime.now(timezone.utc)
        if not (start <= now <= end) and not self.dry_run:
            return []  # webcams only give "now"; historical frames aren't available
        out = []
        for cam in self.cameras(aoi):
            data = fixture_image() if self.dry_run else self.fetch(cam["url"])
            ts = now.strftime("%Y%m%dT%H%M%SZ")
            path, digest = self.store.write(f"webcam/{aoi.id}/{cam['id']}/{ts}.jpg", data)
            out.append(
                Record(
                    source=f"webcam:{cam['id']}", modality="RGB", aoi_id=aoi.id, captured_at=now,
                    uri=cam["url"], sha256=digest, bytes=len(data), local_path=str(path),
                    meta={k: cam.get(k) for k in ("lat", "lon", "licence")}, dry_run=self.dry_run,
                )
            )
        return out
