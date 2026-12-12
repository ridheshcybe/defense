import hashlib
import io
import json

import pytest

from pipeline import datasets as ds
from pipeline.records import ImmutableRawError


def fake_fetch(routes: dict):
    def fetch(url: str) -> bytes:
        for prefix, body in routes.items():
            if url.startswith(prefix):
                return json.dumps(body(url) if callable(body) else body).encode()
        raise AssertionError(f"unexpected url {url}")
    return fetch


class FakeResp(io.BytesIO):
    def __init__(self, data: bytes, status: int = 200):
        super().__init__(data)
        self.status = status


def opener_for(data: bytes, honour_range: bool = True, calls: list | None = None):
    def opener(req):
        if calls is not None:
            calls.append(req)
        rng = req.get_header("Range")
        if rng and honour_range:
            start = int(rng.split("=")[1].rstrip("-"))
            return FakeResp(data[start:], 206)
        return FakeResp(data, 200)
    return opener


def md5(b: bytes) -> str:
    return "md5:" + hashlib.md5(b).hexdigest()


# --------------------------------------------------------------- resolvers

def test_zenodo_resolver():
    fetch = fake_fetch({"https://zenodo.org/api/records/1": {"files": [
        {"key": "a.zip", "size": 3, "checksum": "md5:x", "links": {"self": "https://z/a"}},
        {"key": "b.zip", "size": 4, "checksum": "md5:y", "links": {}},
    ]}})
    files = ds.zenodo("1")(fetch)
    assert [f.rel for f in files] == ["a.zip", "b.zip"]
    assert files[0].url == "https://z/a" and files[0].checksum == "md5:x"
    assert "records/1/files/b.zip" in files[1].url


def test_hf_resolver_uses_lfs_sha():
    fetch = fake_fetch({"https://huggingface.co/api/datasets/o/r/tree/main": [
        {"type": "directory", "path": "raw"},
        {"type": "file", "path": "raw/x.h5", "size": 9, "lfs": {"oid": "ab"}},
        {"type": "file", "path": "README.md", "size": 2},
    ]})
    files = ds.huggingface("o/r")(fetch)
    assert [(f.rel, f.checksum) for f in files] == [("raw/x.h5", "sha256:ab"), ("README.md", None)]
    assert files[0].url.endswith("/datasets/o/r/resolve/main/raw/x.h5")


def test_gcs_resolver_paginates():
    def page(url):
        if "pageToken=t2" in url:
            return {"items": [{"name": "p/b.tif", "size": "2", "md5Hash": "AAAA"}]}
        return {"items": [{"name": "p/", "size": "0"}, {"name": "p/a.tif", "size": "1"}],
                "nextPageToken": "t2"}
    files = ds.gcs_bucket("bk", "p/")(fake_fetch({"https://storage.googleapis.com/storage/v1/b/bk/o": page}))
    assert [f.rel for f in files] == ["p/a.tif", "p/b.tif"]
    assert files[1].size == 2 and files[1].checksum == "md5b64:AAAA"


def test_stac_resolver_filters_roles():
    fetch = fake_fetch({
        "https://s/col.json": {"links": [{"rel": "item", "href": "i1/i1.json"}, {"rel": "root", "href": "x"}]},
        "https://s/i1/i1.json": {"id": "i1", "assets": {
            "data": {"href": "https://d/i1.tiff", "roles": ["data"], "file:size": 10},
            "thumb": {"href": "t.png", "roles": ["thumbnail"]},
        }},
    })
    files = ds.stac_collection("https://s/col.json")(fetch)
    assert [(f.rel, f.size) for f in files] == [("i1/i1.tiff", 10)]


def test_select_include_and_max():
    fs = [ds.RemoteFile("u", r) for r in ("a/1.tif", "a/2.tif", "b/3.tif")]
    assert [f.rel for f in ds.select(fs, ["a/*"])] == ["a/1.tif", "a/2.tif"]
    assert len(ds.select(fs, [], max_files=1)) == 1


# --------------------------------------------------------------- download

def test_download_then_skip_existing(tmp_path):
    data = b"hello world"
    f = ds.RemoteFile("https://x/f", "sub/f.bin", len(data), md5(data))
    calls = []
    path, status = ds.download_file(f, tmp_path, opener_for(data, calls=calls))
    assert status == "downloaded" and path.read_bytes() == data
    _, status = ds.download_file(f, tmp_path, opener_for(data, calls=calls))
    assert status == "exists" and len(calls) == 1
    assert not list(tmp_path.rglob("*.part"))


def test_existing_mismatch_never_overwritten(tmp_path):
    (tmp_path / "f.bin").write_bytes(b"old")
    f = ds.RemoteFile("https://x/f", "f.bin", 3, md5(b"new"))
    with pytest.raises(ImmutableRawError):
        ds.download_file(f, tmp_path, opener_for(b"new"))
    assert (tmp_path / "f.bin").read_bytes() == b"old"


def test_resume_from_part(tmp_path):
    data = b"0123456789"
    (tmp_path / "f.bin.part").write_bytes(data[:4])
    calls = []
    f = ds.RemoteFile("https://x/f", "f.bin", len(data), md5(data))
    ds.download_file(f, tmp_path, opener_for(data, calls=calls))
    assert calls[0].get_header("Range") == "bytes=4-"
    assert (tmp_path / "f.bin").read_bytes() == data


def test_resume_ignored_by_server_restarts(tmp_path):
    data = b"0123456789"
    (tmp_path / "f.bin.part").write_bytes(b"junk")
    f = ds.RemoteFile("https://x/f", "f.bin", len(data), md5(data))
    ds.download_file(f, tmp_path, opener_for(data, honour_range=False))
    assert (tmp_path / "f.bin").read_bytes() == data


def test_bad_checksum_discards_part(tmp_path):
    f = ds.RemoteFile("https://x/f", "f.bin", 3, md5(b"abc"))
    with pytest.raises(ImmutableRawError):
        ds.download_file(f, tmp_path, opener_for(b"abd"))
    assert not (tmp_path / "f.bin").exists() and not (tmp_path / "f.bin.part").exists()


def test_md5b64_and_sha256_checksums(tmp_path):
    import base64
    data = b"xyz"
    b64 = base64.b64encode(hashlib.md5(data).digest()).decode()
    ds.download_file(ds.RemoteFile("https://x/a", "a", 3, f"md5b64:{b64}"), tmp_path, opener_for(data))
    ds.download_file(ds.RemoteFile("https://x/b", "b", 3, "sha256:" + hashlib.sha256(data).hexdigest()),
                     tmp_path, opener_for(data))


def test_path_traversal_rejected(tmp_path):
    with pytest.raises(ValueError):
        ds.download_file(ds.RemoteFile("https://x/e", "../evil", 1), tmp_path / "d", opener_for(b"x"))


# --------------------------------------------------------------- CLI

def test_registry_matches_docs():
    text = open("docs/DATASETS.md", encoding="utf-8").read()
    for sid in ds.REGISTRY:
        assert f"`{sid}`" in text, sid
    assert not ds.REGISTRY["hyspecnet11k"].auto


def test_cli_manual_dataset_exits_2(capsys):
    assert ds.main(["download", "hyspecnet11k"]) == 2
    assert "COLAB_RUNBOOK" in capsys.readouterr().out


def test_cli_download_writes_source_and_files(tmp_path, monkeypatch):
    data = b"payload"
    spec = ds.DatasetSpec("toy", "Toy", "MS", "incident", "CC-BY-4.0", True,
                          lambda fetch: [ds.RemoteFile("https://x/a", "a.bin", len(data), md5(data)),
                                         ds.RemoteFile("https://x/b", "skip/b.bin", 1)],
                          default_include=("a.*",))
    monkeypatch.setitem(ds.REGISTRY, "toy", spec)
    assert ds.main(["download", "toy", "--root", str(tmp_path)], opener=opener_for(data)) == 0
    assert (tmp_path / "toy" / "a.bin").read_bytes() == data
    assert not (tmp_path / "toy" / "skip").exists()
    lines = (tmp_path / "toy" / "SOURCE.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    src = json.loads(lines[0])
    assert src["licence"] == "CC-BY-4.0" and [f["rel"] for f in src["files"]] == ["a.bin"]
