"""Raw record model + write-once raw storage.

Rule: data/raw/ is immutable. `RawStore.write` refuses to overwrite an existing file
with different bytes, and is a no-op if the same bytes are already there.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

BBox = tuple[float, float, float, float]


@dataclass
class AOIRef:
    id: str
    name: str
    bbox: BBox


@dataclass
class Record:
    source: str            # e.g. "sentinel2-earthsearch", "webcam:<id>", "rss:<feed>"
    modality: str          # HS | MS | RGB | VID | TXT
    aoi_id: str
    captured_at: datetime
    uri: str               # where the original lives (remote URL or local path)
    sha256: str = ""
    bytes: int = 0
    local_path: str = ""   # path under data/raw/ if bytes were stored
    meta: dict = field(default_factory=dict)
    quality: dict = field(default_factory=dict)
    dry_run: bool = False

    def to_row(self) -> dict:
        d = asdict(self)
        d["captured_at"] = self.captured_at.astimezone(timezone.utc).isoformat()
        d["meta"] = json.dumps(self.meta, sort_keys=True, default=str)
        d["quality"] = json.dumps(self.quality, sort_keys=True, default=str)
        return d


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class ImmutableRawError(RuntimeError):
    pass


class RawStore:
    def __init__(self, root: Path | str = "data/raw"):
        self.root = Path(root)

    def write(self, rel: str, data: bytes) -> tuple[Path, str]:
        path = self.root / rel
        digest = sha256_bytes(data)
        if path.exists():
            if sha256_bytes(path.read_bytes()) != digest:
                raise ImmutableRawError(f"{path} exists with different content; data/raw is write-once")
            return path, digest
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(path)
        return path, digest
