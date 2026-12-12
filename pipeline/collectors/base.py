from __future__ import annotations

import urllib.request
from abc import ABC, abstractmethod
from datetime import datetime
from pathlib import Path

from pipeline.records import AOIRef, RawStore, Record

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
USER_AGENT = "SentinelFusion-collector/0.1"


def http_get(url: str, data: bytes | None = None, headers: dict | None = None, timeout: float = 30) -> bytes:
    req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - URLs come from config
        return r.read()


class Collector(ABC):
    """Fetch observations for an AOI and time window.

    dry_run=True never touches the network: it reads fixtures from tests/fixtures/ and
    marks records `dry_run=True`. Live mode needs no keys for the default sources.
    """

    name: str = "base"

    def __init__(self, store: RawStore | None = None, dry_run: bool = True, fetch=http_get, config: dict | None = None):
        self.store = store or RawStore()
        self.dry_run = dry_run
        self.fetch = fetch
        self.config = config or {}

    @abstractmethod
    def collect(self, aoi: AOIRef, start: datetime, end: datetime) -> list[Record]: ...
