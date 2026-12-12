"""Sentinel-2 L2A scene collector via the public Earth Search STAC API (no key needed).

Records point at the remote COG assets (they are large); only the small thumbnail /
metadata JSON is stored in data/raw/. Full-band downloads happen in preprocessing (T51/T52).
"""
from __future__ import annotations

import json
from datetime import datetime

from pipeline.collectors.base import FIXTURES, Collector
from pipeline.records import AOIRef, Record, sha256_bytes

STAC_SEARCH = "https://earth-search.aws.element84.com/v1/search"
COLLECTION = "sentinel-2-l2a"
BANDS = ["coastal", "blue", "green", "red", "rededge1", "rededge2", "rededge3", "nir", "nir08",
         "nir09", "swir16", "swir22", "scl"]


class SatelliteCollector(Collector):
    name = "satellite"

    def search(self, aoi: AOIRef, start: datetime, end: datetime) -> dict:
        if self.dry_run:
            return json.loads((FIXTURES / "stac_search.json").read_text(encoding="utf-8"))
        body = {
            "collections": [COLLECTION],
            "bbox": list(aoi.bbox),
            "datetime": f"{start.isoformat().replace('+00:00', 'Z')}/{end.isoformat().replace('+00:00', 'Z')}",
            "limit": int(self.config.get("limit", 20)),
            "query": {"eo:cloud_cover": {"lt": float(self.config.get("max_cloud", 80))}},
        }
        raw = self.fetch(STAC_SEARCH, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        return json.loads(raw)

    def collect(self, aoi: AOIRef, start: datetime, end: datetime) -> list[Record]:
        out: list[Record] = []
        for item in self.search(aoi, start, end).get("features", []):
            props = item.get("properties", {})
            assets = item.get("assets", {})
            meta_bytes = json.dumps(item, sort_keys=True).encode()
            path, digest = self.store.write(f"sentinel2/{aoi.id}/{item['id']}.json", meta_bytes)
            out.append(
                Record(
                    source="sentinel2-earthsearch",
                    modality="MS",
                    aoi_id=aoi.id,
                    captured_at=datetime.fromisoformat(props["datetime"].replace("Z", "+00:00")),
                    uri=item.get("links", [{}])[0].get("href", "") or f"stac:{item['id']}",
                    sha256=digest,
                    bytes=len(meta_bytes),
                    local_path=str(path),
                    meta={
                        "item_id": item["id"],
                        "cloud_cover": props.get("eo:cloud_cover"),
                        "platform": props.get("platform"),
                        "mgrs_tile": props.get("s2:mgrs_tile") or props.get("grid:code"),
                        "bands": {b: assets[b]["href"] for b in BANDS if b in assets},
                        "thumbnail": assets.get("thumbnail", {}).get("href"),
                        "metadata_sha256": sha256_bytes(meta_bytes),
                    },
                    dry_run=self.dry_run,
                )
            )
        return out
