"""CLI: run collectors for an AOI, apply quality rules, append to the manifest.

  python -m pipeline.collect --source satellite --aoi-id aoi_0001 \
      --aoi-name "Lake Maggiore" --bbox 8.45 45.80 8.75 46.10 --days 14 --dry-run

Without --dry-run, satellite and news work with no keys (public STAC / RSS). Webcams need
configs/webcams.yaml. Config files are optional YAML: configs/collectors.yaml.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from pipeline import quality
from pipeline.collectors import COLLECTORS
from pipeline.manifest import Manifest
from pipeline.records import AOIRef, RawStore, Record


def run(source: str, aoi: AOIRef, start: datetime, end: datetime, *, dry_run: bool,
        raw_root: Path, config: dict | None = None) -> tuple[list[Record], int]:
    store = RawStore(raw_root)
    manifest = Manifest(raw_root / "manifest.csv")
    seen = manifest.hashes()
    collector = COLLECTORS[source](store, dry_run=dry_run, config=config or {})
    records = collector.collect(aoi, start, end)
    for r in records:
        img = Path(r.local_path).read_bytes() if r.modality in ("RGB", "VID") and r.local_path else None
        r.quality = quality.check(r, seen, image_bytes=img)
        seen.add(r.sha256)
    return records, manifest.append(records)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=sorted(COLLECTORS), required=True)
    ap.add_argument("--aoi-id", required=True)
    ap.add_argument("--aoi-name", default="")
    ap.add_argument("--bbox", type=float, nargs=4, required=True, metavar=("MIN_LON", "MIN_LAT", "MAX_LON", "MAX_LAT"))
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--raw-root", type=Path, default=Path("data/raw"))
    ap.add_argument("--config", type=Path, default=Path("configs/collectors.yaml"))
    a = ap.parse_args(argv)

    cfg = yaml.safe_load(a.config.read_text(encoding="utf-8")) if a.config.exists() else {}
    end = datetime.now(timezone.utc)
    if a.dry_run:  # fixtures are dated Dec 2026; use a window that contains them
        end = max(end, datetime(2026, 12, 12, tzinfo=timezone.utc))
    aoi = AOIRef(a.aoi_id, a.aoi_name or a.aoi_id, tuple(a.bbox))
    records, added = run(a.source, aoi, end - timedelta(days=a.days), end, dry_run=a.dry_run,
                         raw_root=a.raw_root, config=cfg)
    for r in records:
        status = "PASS" if r.quality["passed"] else "FAIL " + ",".join(k for k, c in r.quality["checks"].items() if not c["ok"])
        print(f"{r.modality:3} {r.captured_at:%Y-%m-%d %H:%M} {r.source:28} {status}")
    print(f"{len(records)} record(s), {added} new in {a.raw_root / 'manifest.csv'}{' (dry run)' if a.dry_run else ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
