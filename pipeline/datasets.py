"""Public dataset downloader (T50).

Registry of every dataset in docs/DATASETS.md. Datasets with `auto=True` are public and
need no login: their file list is resolved from the host's API (Zenodo, Hugging Face, a
public GCS bucket or a STAC collection), then each file is streamed to
`<root>/<dataset_id>/<rel>` with resume and checksum verification.

Gated, retracted or login-only datasets (`auto=False`) are never downloaded; the CLI prints
the manual steps (also in docs/COLAB_RUNBOOK.md) and exits with code 2.

data/raw/ is write-once: an existing file is verified and skipped; if it does not match
the expected size/checksum, ImmutableRawError is raised and nothing is overwritten.

CLI:
    python -m pipeline.datasets list
    python -m pipeline.datasets plan sen2fire
    python -m pipeline.datasets download marida --root data/raw
    python -m pipeline.datasets download sen1floods11 --include "v1.1/splits/*" --include "v1.1/data/flood_events/HandLabeled/*"
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

from pipeline.records import ImmutableRawError

USER_AGENT = "sentinelfusion-datasets/0.1"
CHUNK = 1 << 20  # 1 MiB


@dataclass(frozen=True)
class RemoteFile:
    url: str
    rel: str                      # path under <root>/<dataset_id>/
    size: int | None = None
    checksum: str | None = None   # "md5:<hex>" or "sha256:<hex>"


Fetcher = Callable[[str], bytes]  # GET url -> body (small JSON responses only)


def http_get(url: str, timeout: float = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _get_json(fetch: Fetcher, url: str) -> dict:
    return json.loads(fetch(url).decode("utf-8"))


# ---------------------------------------------------------------- resolvers

def zenodo(record: str, files: Iterable[str] | None = None):
    def resolve(fetch: Fetcher) -> list[RemoteFile]:
        d = _get_json(fetch, f"https://zenodo.org/api/records/{record}")
        out = []
        for f in d["files"]:
            if files is not None and f["key"] not in files:
                continue
            url = f.get("links", {}).get("self") or (
                f"https://zenodo.org/records/{record}/files/{urllib.parse.quote(f['key'])}?download=1")
            out.append(RemoteFile(url, f["key"], f.get("size"), f.get("checksum")))
        return out
    return resolve


def huggingface(repo: str, revision: str = "main"):
    def resolve(fetch: Fetcher) -> list[RemoteFile]:
        d = _get_json(fetch, f"https://huggingface.co/api/datasets/{repo}/tree/{revision}?recursive=true")
        out = []
        for f in d:
            if f.get("type") != "file":
                continue
            p = f["path"]
            lfs = f.get("lfs") or {}
            out.append(RemoteFile(
                f"https://huggingface.co/datasets/{repo}/resolve/{revision}/{urllib.parse.quote(p)}",
                p, f.get("size"), f"sha256:{lfs['oid']}" if lfs.get("oid") else None))
        return out
    return resolve


def gcs_bucket(bucket: str, prefix: str = ""):
    def resolve(fetch: Fetcher) -> list[RemoteFile]:
        out, token = [], None
        while True:
            q = {"prefix": prefix, "maxResults": "1000"}
            if token:
                q["pageToken"] = token
            d = _get_json(fetch, f"https://storage.googleapis.com/storage/v1/b/{bucket}/o?"
                          + urllib.parse.urlencode(q))
            for it in d.get("items", []):
                name = it["name"]
                if name.endswith("/"):
                    continue
                md5 = it.get("md5Hash")
                out.append(RemoteFile(
                    f"https://storage.googleapis.com/{bucket}/{urllib.parse.quote(name)}",
                    name, int(it["size"]), f"md5b64:{md5}" if md5 else None))
            token = d.get("nextPageToken")
            if not token:
                return out
    return resolve


def stac_collection(url: str, roles: tuple[str, ...] = ("data", "data-mask")):
    def resolve(fetch: Fetcher) -> list[RemoteFile]:
        col = _get_json(fetch, url)
        out = []
        for link in col.get("links", []):
            if link.get("rel") != "item":
                continue
            item_url = urllib.parse.urljoin(url, link["href"])
            item = _get_json(fetch, item_url)
            for asset in item.get("assets", {}).values():
                if not set(asset.get("roles", [])) & set(roles):
                    continue
                href = urllib.parse.urljoin(item_url, asset["href"])
                name = Path(urllib.parse.urlparse(href).path).name
                out.append(RemoteFile(href, f"{item['id']}/{name}", asset.get("file:size")))
        return out
    return resolve


# ---------------------------------------------------------------- registry

@dataclass(frozen=True)
class DatasetSpec:
    id: str
    name: str
    modality: str                         # HS | MS | SAR+MS ...
    role: str                             # pretrain | incident | live
    licence: str
    auto: bool
    resolver: Callable[[Fetcher], list[RemoteFile]] | None = None
    incident_types: tuple[str, ...] = ()
    manual_steps: str = ""
    default_include: tuple[str, ...] = field(default=())


_EHU = ("The EHU host (https://www.ehu.eus/ccwintco/index.php/Hyperspectral_Remote_Sensing_Scenes) "
        "returns 403 to scripted downloads. Open the page in a browser, download {files}, and "
        "copy them to Drive sentinelfusion/data/raw/{id}/ (and locally data/raw/{id}/).")

REGISTRY: dict[str, DatasetSpec] = {s.id: s for s in [
    DatasetSpec("indian_pines", "Indian Pines", "HS", "pretrain", "academic use (unconfirmed)", False,
                manual_steps=_EHU.format(files="Indian_pines_corrected.mat and Indian_pines_gt.mat",
                                         id="indian_pines")),
    DatasetSpec("salinas", "Salinas", "HS", "pretrain", "academic use (unconfirmed)", False,
                manual_steps=_EHU.format(files="Salinas_corrected.mat and Salinas_gt.mat", id="salinas")),
    DatasetSpec("wyvern_open", "Wyvern Open Data (L1B)", "HS", "pretrain", "CC-BY-4.0", True,
                stac_collection("https://wyvern-odp.com/l1b/collection.json")),
    DatasetSpec("hypso1_slc", "HYPSO-1 Sea-Land-Cloud", "HS", "pretrain", "open access (unconfirmed)", False,
                manual_steps="Download from https://www.ntnu.edu/smallsat/labeld-data or DataverseNO "
                             "DOI 10.18710/ZR0MVS into data/raw/hypso1_slc/."),
    DatasetSpec("mdas", "MDAS Augsburg", "HS+MS+SAR", "pretrain", "open access (unconfirmed)", False,
                manual_steps="Download from mediaTUM DOI 10.14459/2022mp1657312 into data/raw/mdas/."),
    DatasetSpec("ticino", "Ticino", "HS+RGB+DTM", "pretrain", "unknown", False,
                manual_steps="No public repository found. Request from Barbato et al. (ESWA 2024, "
                             "DOI 10.1016/j.eswa.2024.123600)."),
    DatasetSpec("hyspecnet11k", "HySpecNet-11k", "HS", "pretrain", "conflicting (CC0 vs retracted)", False,
                manual_steps="Gated/retracted. See docs/COLAB_RUNBOOK.md 'Manual: HySpecNet-11k'."),
    DatasetSpec("sentinel2_l2a", "Sentinel-2 L2A", "MS", "live", "Copernicus open", False,
                manual_steps="Not a bulk download: use `python -m pipeline.collect --source satellite` "
                             "(STAC windows per AOI)."),
    DatasetSpec("sen1floods11", "Sen1Floods11 v1.1", "SAR+MS", "incident", "unconfirmed", True,
                gcs_bucket("sen1floods11", "v1.1/"), incident_types=("flood",),
                default_include=("v1.1/splits/*", "v1.1/Sen1Floods11_Metadata.geojson",
                                 "v1.1/data/flood_events/HandLabeled/*")),
    DatasetSpec("sen2fire", "Sen2Fire", "MS", "incident", "CC-BY-4.0", True,
                zenodo("10881058"), incident_types=("wildfire",)),
    DatasetSpec("cabuar", "CaBuAr", "MS", "incident", "CDLA-Permissive-2.0", True,
                huggingface("DarthReca/california_burned_areas"), incident_types=("wildfire",),
                default_include=("raw/patched/*", "metadata.parquet", "README.md")),
    DatasetSpec("marida", "MARIDA", "MS", "incident", "CC-BY-4.0", True,
                zenodo("5151941"), incident_types=("algal_bloom",)),
    DatasetSpec("med_oil_slicks", "E. Mediterranean oil slicks", "SAR", "incident", "unconfirmed", False,
                incident_types=("oil_spill",),
                manual_steps="Download from PANGAEA DOI 10.1594/PANGAEA.980773 into data/raw/med_oil_slicks/."),
]}


# ---------------------------------------------------------------- download

def select(files: list[RemoteFile], include: Iterable[str] = (), max_files: int | None = None) -> list[RemoteFile]:
    pats = list(include)
    out = [f for f in files if not pats or any(fnmatch.fnmatch(f.rel, p) for p in pats)]
    return out[:max_files] if max_files else out


def _hasher(checksum: str | None):
    if not checksum:
        return None, None
    algo, _, want = checksum.partition(":")
    if algo == "md5b64":
        import base64
        return hashlib.md5(), base64.b64decode(want).hex()
    return hashlib.new(algo), want.lower()


def _verify(path: Path, f: RemoteFile) -> None:
    if f.size is not None and path.stat().st_size != f.size:
        raise ImmutableRawError(f"{path}: size {path.stat().st_size} != expected {f.size}")
    h, want = _hasher(f.checksum)
    if h is not None:
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(CHUNK), b""):
                h.update(chunk)
        if h.hexdigest() != want:
            raise ImmutableRawError(f"{path}: checksum mismatch ({f.checksum})")


def _safe_target(base: Path, rel: str) -> Path:
    target = (base / rel).resolve()
    if base.resolve() not in target.parents:
        raise ValueError(f"refusing path outside dataset dir: {rel}")
    return target


Opener = Callable[[urllib.request.Request], object]


def download_file(f: RemoteFile, base: Path, opener: Opener | None = None) -> tuple[Path, str]:
    """Return (path, status) where status is 'exists' or 'downloaded'."""
    opener = opener or (lambda req: urllib.request.urlopen(req, timeout=120))
    target = _safe_target(base, f.rel)
    if target.exists():
        _verify(target, f)  # raises if it differs: never overwrite raw data
        return target, "exists"
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    headers = {"User-Agent": USER_AGENT}
    if have:
        headers["Range"] = f"bytes={have}-"
    with opener(urllib.request.Request(f.url, headers=headers)) as r:
        status = getattr(r, "status", 200)
        mode = "ab" if have and status == 206 else "wb"
        with part.open(mode) as out:
            for chunk in iter(lambda: r.read(CHUNK), b""):
                out.write(chunk)
    try:
        _verify(part, f)
    except ImmutableRawError:
        part.unlink(missing_ok=True)
        raise
    part.replace(target)
    return target, "downloaded"


def write_source(base: Path, spec: DatasetSpec, files: list[RemoteFile]) -> None:
    """Record provenance once per dataset dir (write-once like the rest of data/raw)."""
    p = base / "SOURCE.json"
    if p.exists():
        return
    base.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({
        "dataset_id": spec.id, "name": spec.name, "licence": spec.licence,
        "downloaded_at": datetime.now(timezone.utc).isoformat(),
        "files": [{"rel": f.rel, "url": f.url, "size": f.size, "checksum": f.checksum} for f in files],
    }, indent=2), encoding="utf-8")


def _fmt_size(n: int | None) -> str:
    if n is None:
        return "?"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def main(argv: list[str] | None = None, fetch: Fetcher = http_get, opener: Opener | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m pipeline.datasets")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    for name in ("plan", "download"):
        p = sub.add_parser(name)
        p.add_argument("dataset")
        p.add_argument("--root", default="data/raw")
        p.add_argument("--include", action="append", default=None,
                       help="glob on file path (repeatable); default: the dataset's default_include")
        p.add_argument("--all", action="store_true", help="ignore default_include")
        p.add_argument("--max-files", type=int, default=None)
    a = ap.parse_args(argv)

    if a.cmd == "list":
        for s in REGISTRY.values():
            print(f"{s.id:16} {'auto' if s.auto else 'MANUAL':6} {s.role:9} {s.modality:11} {s.licence}")
        return 0

    spec = REGISTRY.get(a.dataset)
    if spec is None:
        print(f"unknown dataset {a.dataset!r}; see `list`", file=sys.stderr)
        return 1
    if not spec.auto:
        print(f"{spec.id} is not auto-downloadable.\nManual steps: {spec.manual_steps}")
        return 2
    include = [] if a.all else (a.include if a.include is not None else list(spec.default_include))
    files = select(spec.resolver(fetch), include, a.max_files)
    total = sum(f.size or 0 for f in files)
    print(f"{spec.id}: {len(files)} files, {_fmt_size(total)} ({spec.licence})")
    if a.cmd == "plan":
        for f in files:
            print(f"  {_fmt_size(f.size):>10}  {f.rel}")
        return 0
    base = Path(a.root) / spec.id
    write_source(base, spec, files)
    for i, f in enumerate(files, 1):
        path, status = download_file(f, base, opener)
        print(f"[{i}/{len(files)}] {status:10} {f.rel}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
