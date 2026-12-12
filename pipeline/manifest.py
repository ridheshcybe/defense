"""Append-only collection manifest (T57): data/raw/manifest.csv.

One row per Record. Rows are never rewritten; duplicates (same sha256) are skipped.
"""
from __future__ import annotations

import csv
from pathlib import Path

from pipeline.records import Record

COLUMNS = ["sha256", "source", "modality", "aoi_id", "captured_at", "uri", "bytes",
           "local_path", "dry_run", "quality_passed", "meta", "quality"]


class Manifest:
    def __init__(self, path: Path | str = "data/raw/manifest.csv"):
        self.path = Path(path)

    def hashes(self) -> set[str]:
        if not self.path.exists():
            return set()
        with self.path.open(encoding="utf-8", newline="") as f:
            return {r["sha256"] for r in csv.DictReader(f)}

    def rows(self) -> list[dict]:
        if not self.path.exists():
            return []
        with self.path.open(encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))

    def append(self, records: list[Record]) -> int:
        seen = self.hashes()
        new = [r for r in records if r.sha256 and r.sha256 not in seen]
        if not new:
            return 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fresh = not self.path.exists()
        with self.path.open("a", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
            if fresh:
                w.writeheader()
            for r in new:
                row = r.to_row()
                row["quality_passed"] = r.quality.get("passed", "")
                w.writerow(row)
                seen.add(r.sha256)
        return len(new)
