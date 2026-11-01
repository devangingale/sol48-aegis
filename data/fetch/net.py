from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

from .common import download, fetch_one, manifest_add, raw_root, record_failure

S3 = "https://asc-pds-services.s3.us-west-2.amazonaws.com/"
USGOV = "USGS Astrogeology / NASA PDS public domain (US Government work)"


def get(url: str, *, timeout: int = 60) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "Sol48-AEGIS-data-fetch/1.0"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def s3_list(prefix: str) -> list[dict]:
    found, token = [], None
    while True:
        params = {"list-type": "2", "prefix": prefix}
        if token:
            params["continuation-token"] = token
        url = S3 + "?" + urllib.parse.urlencode(params)
        xml = ET.fromstring(get(url))
        ns = {"s": "http://s3.amazonaws.com/doc/2006-03-01/"}
        for node in xml.findall("s:Contents", ns):
            found.append({"key": node.findtext("s:Key", default="", namespaces=ns),
                          "size": int(node.findtext("s:Size", default="0", namespaces=ns))})
        more = xml.findtext("s:IsTruncated", default="false", namespaces=ns).lower() == "true"
        token = xml.findtext("s:NextContinuationToken", default="", namespaces=ns) if more else None
        if not token:
            return found


def s3_url(key: str) -> str:
    return S3 + urllib.parse.quote(key, safe="/")


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hrefs = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.hrefs.append(href)


def html_links(url: str) -> list[str]:
    parser = Links()
    parser.feed(get(url).decode("utf-8", errors="replace"))
    return parser.hrefs


def store_json(dataset: str, filename: str, url: str, obj, *, licence: str,
               citation: str, notes: str = "") -> dict:
    dest = raw_root() / dataset / filename
    dest.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()
    digest = __import__("hashlib").sha256(payload).hexdigest()
    # Snapshot JSON is generated from a source response and intentionally rewritten on each build.
    dest.write_bytes(payload)
    item = {"path": dest.resolve().relative_to(raw_root().resolve()).as_posix(),
            "bytes": len(payload), "sha256": digest}
    manifest_add(dataset, [item], url, licence, citation, notes)
    return item


def common_failure(dataset, url, licence, citation, exc):
    record_failure(dataset, url, licence, citation, f"{type(exc).__name__}: {exc}")


def collect_files(dataset: str, candidates: list[dict], *, licence: str, citation: str,
                  notes: str = "") -> list[dict]:
    results = []
    for obj in candidates:
        key = obj["key"]
        dest = raw_root() / dataset / key.rsplit("/", 1)[-1]
        digest = download(s3_url(key), dest, obj.get("size") or None)
        results.append({"path": dest.resolve().relative_to(raw_root().resolve()).as_posix(),
                        "bytes": dest.stat().st_size, "sha256": digest})
    manifest_add(dataset, results, S3, licence, citation, notes)
    return results


def requests_per_second():
    """DONKI guard for sequential API requests."""
    time.sleep(1.05)
