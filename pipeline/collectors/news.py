"""RSS news collector. Feeds come from config (configs/news_feeds.yaml: [{id, url}]).

An item is kept if it falls in the time window and mentions the AOI (any word of the AOI
name longer than 3 letters, or an extra `aoi_terms` entry) AND an incident keyword.
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from pipeline.collectors.base import FIXTURES, Collector
from pipeline.records import AOIRef, Record

INCIDENT_WORDS = ("fire", "smoke", "flood", "oil", "spill", "algae", "algal", "bloom", "plume",
                  "leak", "landslide", "mudslide", "pollution", "contamination", "emission")


def _when(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def parse_rss(xml_bytes: bytes) -> list[dict]:
    root = ET.fromstring(xml_bytes)
    items = []
    for it in root.iter("item"):
        items.append({
            "title": (it.findtext("title") or "").strip(),
            "link": (it.findtext("link") or "").strip(),
            "summary": re.sub(r"<[^>]+>", " ", it.findtext("description") or "").strip(),
            "published": _when(it.findtext("pubDate")),
        })
    return items


class NewsCollector(Collector):
    name = "news"

    def feeds(self) -> list[dict]:
        feeds = self.config.get("news_feeds", [])
        if self.dry_run and not feeds:
            feeds = [{"id": "fixture", "url": "fixture://news.xml"}]
        return feeds

    def _terms(self, aoi: AOIRef) -> list[str]:
        words = [w.lower() for w in re.findall(r"[A-Za-z]+", aoi.name) if len(w) > 3 and w.lower() != "demo"]
        return words + [t.lower() for t in self.config.get("aoi_terms", {}).get(aoi.id, [])]

    def collect(self, aoi: AOIRef, start: datetime, end: datetime) -> list[Record]:
        terms = self._terms(aoi)
        out = []
        for feed in self.feeds():
            raw = (FIXTURES / "news.xml").read_bytes() if self.dry_run else self.fetch(feed["url"])
            for item in parse_rss(raw):
                when = item["published"]
                if when is None or not (start <= when <= end):
                    continue
                text = f"{item['title']}. {item['summary']}"
                low = text.lower()
                if not any(t in low for t in terms) or not any(w in low for w in INCIDENT_WORDS):
                    continue
                payload = json.dumps({**item, "published": when.isoformat(), "feed": feed["id"]}, sort_keys=True).encode()
                key = re.sub(r"[^A-Za-z0-9]+", "_", item["link"] or item["title"])[-80:]
                path, digest = self.store.write(f"news/{aoi.id}/{feed['id']}/{key}.json", payload)
                out.append(
                    Record(
                        source=f"rss:{feed['id']}", modality="TXT", aoi_id=aoi.id, captured_at=when,
                        uri=item["link"], sha256=digest, bytes=len(payload), local_path=str(path),
                        meta={"title": item["title"], "text": text}, dry_run=self.dry_run,
                    )
                )
        return out
