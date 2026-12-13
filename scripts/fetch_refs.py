"""Fetch verified bibliographic metadata for the Paper 1 seed list (T84).

Every entry in docs/research/seeds.yaml names a DOI or an arXiv id. This script fetches
the record from Crossref (DOI) or the arXiv API, checks that the fetched title matches the
expected words, and writes docs/research/references.bib and docs/research/seeds.json from
the FETCHED metadata only (nothing typed by hand ends up in the .bib). Entries that fail
are reported and left out.

    python scripts/fetch_refs.py            # all entries
    python scripts/fetch_refs.py --only gal2016dropout

Only identifiers are sent to the services; requests use a generic client name.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
RESEARCH = ROOT / "docs" / "research"
UA = {"User-Agent": "sentinelfusion-refs/0.1 (bibliography fetcher)"}
ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except Exception:  # noqa: BLE001 - retry transient network errors
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("unreachable")


def datacite(doi: str) -> dict:
    """Dataset DOIs (e.g. Purdue PURR) are registered with DataCite, not Crossref."""
    d = json.loads(get("https://api.datacite.org/dois/" + urllib.parse.quote(doi)))["data"]["attributes"]
    authors = [(c.get("familyName") or c.get("name", ""), c.get("givenName", "")) for c in d.get("creators", [])]
    return {"title": d["titles"][0]["title"].strip(), "authors": authors, "year": d.get("publicationYear"),
            "venue": d.get("publisher") or "", "volume": None, "pages": None, "doi": d["doi"],
            "type": "dataset", "publisher": d.get("publisher"),
            "abstract": next((x["description"] for x in d.get("descriptions", [])
                              if x.get("descriptionType") == "Abstract"), None)}


def crossref(doi: str) -> dict:
    try:
        raw = get("https://api.crossref.org/works/" + urllib.parse.quote(doi))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return datacite(doi)
        raise
    m = json.loads(raw)["message"]
    venue = (m.get("container-title") or [""])[0] or (m.get("event") or {}).get("name", "")
    if not venue and m.get("type") == "dataset":
        venue = m.get("publisher", "")
    year = (m.get("published-print") or m.get("published-online") or m.get("issued") or {}).get("date-parts", [[None]])[0][0]
    authors = [(a.get("family") or a.get("name", ""), a.get("given", "")) for a in m.get("author", [])]
    return {"title": re.sub(r"\s+", " ", (m.get("title") or [""])[0]).strip(), "authors": authors, "year": year,
            "venue": venue, "volume": m.get("volume"), "pages": m.get("page"), "doi": m["DOI"],
            "type": m.get("type"), "publisher": m.get("publisher"),
            "abstract": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.get("abstract", ""))).strip() or None}


def arxiv(aid: str) -> dict:
    root = ET.fromstring(get("http://export.arxiv.org/api/query?id_list=" + aid))
    e = root.find("a:entry", ATOM)
    if e is None or e.find("a:title", ATOM) is None:
        raise ValueError(f"arXiv id not found: {aid}")
    names = [a.find("a:name", ATOM).text.strip() for a in e.findall("a:author", ATOM)]
    authors = [(n.split()[-1], " ".join(n.split()[:-1])) for n in names]
    journal = e.find("arxiv:journal_ref", ATOM)
    doi = e.find("arxiv:doi", ATOM)
    return {"title": re.sub(r"\s+", " ", e.find("a:title", ATOM).text).strip(), "authors": authors,
            "year": int(e.find("a:published", ATOM).text[:4]), "venue": f"arXiv:{aid}",
            "journal_ref": journal.text.strip() if journal is not None else None,
            "doi": doi.text.strip() if doi is not None else None, "arxiv": aid, "type": "preprint",
            "abstract": re.sub(r"\s+", " ", e.find("a:summary", ATOM).text).strip()}


def words(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", s.lower()))


def tex(s: str) -> str:
    s = s.replace("\u2010", "-").replace("\u2011", "-").replace("\u2013", "--").replace("\u2014", "---")
    s = s.replace("&", r"\&").replace("%", r"\%").replace("_", r"\_").replace("#", r"\#")
    return re.sub(r"<[^>]+>", "", s)       # Crossref titles may carry <i> / <sub> tags


def bibtex(key: str, seed: dict, m: dict) -> str:
    authors = " and ".join(f"{tex(f)}, {tex(g)}" if g else tex(f) for f, g in m["authors"]) or "{unknown}"
    f = {"author": authors, "title": "{{" + tex(m["title"]) + "}}", "year": str(m["year"])}   # double braces keep acronyms
    if m.get("arxiv"):
        kind = "misc"
        f.update(eprint=m["arxiv"], archivePrefix="arXiv", howpublished=f"arXiv:{m['arxiv']}")
        if m.get("journal_ref"):
            f["note"] = tex(m["journal_ref"])
    elif m["type"] == "journal-article":
        kind = "article"
        f["journal"] = tex(m["venue"])
    elif m["type"] in ("proceedings-article", "book-chapter"):
        kind = "inproceedings"
        f["booktitle"] = tex(m["venue"])
    else:
        kind = "misc"
        f["howpublished"] = tex(m["venue"] or m.get("publisher") or "")
    if m.get("url"):
        f["url"] = m["url"]
    if m.get("note") and "note" not in f:
        f["note"] = tex(m["note"])
    for k in ("volume", "pages", "doi"):
        if m.get(k):
            f[k] = tex(str(m[k])) if k != "doi" else m[k]
    body = ",\n".join(f"  {k} = {{{v}}}" if not v.startswith("{") else f"  {k} = {v}" for k, v in f.items())
    return f"@{kind}{{{key},\n{body}\n}}\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", default=str(RESEARCH / "seeds.yaml"))
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--offline", action="store_true", help="rebuild references.bib from seeds.json, no network")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    seeds = yaml.safe_load(Path(a.seeds).read_text(encoding="utf-8"))["papers"]
    out_json = RESEARCH / "seeds.json"
    done = json.loads(out_json.read_text(encoding="utf-8")) if out_json.exists() else {}
    failed = []
    for s in seeds:
        key = s["key"]
        if a.offline or (a.only and key not in a.only):
            continue
        try:
            if s.get("manual"):          # no DOI/arXiv id (e.g. a dataset web page): metadata typed in seeds.yaml
                mm = s["manual"]
                m = {"title": mm["title"], "year": mm.get("year", "n.d."), "type": "manual",
                     "authors": [tuple(a) for a in mm["authors"]], "venue": mm.get("howpublished", ""),
                     "url": mm["url"], "note": mm.get("note", "")}
            else:
                m = crossref(s["doi"]) if s.get("doi") else arxiv(s["arxiv"])
            expect = words(s["expect_title"])
            if not expect <= words(m["title"]):
                raise ValueError(f"title mismatch: got {m['title']!r}")
            done[key] = {**{k: s[k] for k in s if k != "expect_title"}, "fetched": m}
            print(f"ok   {key}: {m['title'][:70]} ({m['year']})")
        except Exception as e:  # noqa: BLE001
            failed.append(key)
            print(f"FAIL {key}: {e}", file=sys.stderr)
        time.sleep(0.5)
    order = [s["key"] for s in seeds if s["key"] in done]
    out_json.write_text(json.dumps({k: done[k] for k in order}, indent=2, ensure_ascii=False), encoding="utf-8")
    bib = "% Generated by scripts/fetch_refs.py from Crossref / arXiv metadata. Do not edit by hand.\n\n"
    bib += "\n".join(bibtex(k, done[k], done[k]["fetched"]) for k in order)
    (RESEARCH / "references.bib").write_text(bib, encoding="utf-8")
    print(f"{len(order)} references written, {len(failed)} failed: {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
