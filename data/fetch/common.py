from __future__ import annotations

import hashlib
import json
import os
import shutil
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable


def root() -> Path:
    return Path(os.environ.get("AEGIS_ROOT", Path(__file__).resolve().parents[4]))


def raw_root() -> Path:
    return root() / "raw-data"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _manifest() -> list[dict]:
    path = raw_root() / "manifest.json"
    if not path.exists():
        return []
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, list):
        raise ValueError(f"Expected a JSON list in {path}")
    return value


def download(url: str, dest: str | Path, expected_size: int | None = None) -> str:
    """Download a file with safe HTTP Range resume and return its SHA-256."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".part")
    manifest_files = []
    for entry in _manifest():
        manifest_files.extend(entry.get("files", []))
    try:
        relative = dest.resolve().relative_to(raw_root().resolve()).as_posix()
    except ValueError:
        relative = dest.name
    recorded = next((item for item in manifest_files
                     if item.get("path", item.get("name")) in (relative, dest.name)), None)
    if dest.is_file() and recorded and recorded.get("sha256"):
        actual = sha256_file(dest)
        if actual == recorded["sha256"] and (expected_size is None or dest.stat().st_size == expected_size):
            return actual

    offset = partial.stat().st_size if partial.exists() else 0
    if expected_size is not None and offset == expected_size:
        digest = sha256_file(partial)
        partial.replace(dest)
        return digest
    if expected_size is not None and offset > expected_size:
        raise IOError(f"Partial file exceeds expected size for {url}: {offset} > {expected_size}")
    headers = {"User-Agent": "Sol48-AEGIS-data-fetch/1.0"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=180) as response:
        status = getattr(response, "status", response.getcode())
        content_range = response.headers.get("Content-Range", "")
        append = offset > 0 and status == 206 and content_range.startswith(f"bytes {offset}-")
        mode = "ab" if append else "wb"
        with partial.open(mode) as stream:
            shutil.copyfileobj(response, stream, length=1024 * 1024)
    size = partial.stat().st_size
    if expected_size is not None and size != expected_size:
        raise IOError(f"Incomplete or unexpected response for {url}: expected {expected_size} bytes, got {size}")
    digest = sha256_file(partial)
    partial.replace(dest)
    return digest


def manifest_add(dataset: str, files: Iterable[dict], source_url: str, licence: str,
                 citation: str, notes: str, status: str = "downloaded") -> dict:
    """Upsert one aggregate entry and its per-file hashes into raw-data/manifest.json."""
    manifest_path = raw_root() / "manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    entries = _manifest()
    if manifest_path.exists():
        backup = manifest_path.with_name(f"manifest.json.bak-{datetime.now().strftime('%Y%m%d')}")
        if not backup.exists():
            shutil.copy2(manifest_path, backup)
    incoming = list(files)
    existing = next((old for old in entries if old.get("dataset") == dataset), {})
    by_path = {item.get("path", item.get("name")): item for item in existing.get("files", [])}
    for item in incoming:
        by_path[item.get("path", item.get("name"))] = item
    file_entries = list(by_path.values())
    entry = {
        "dataset": dataset,
        "path": f"raw-data/{dataset}",
        "bytes_total": sum(int(item["bytes"]) for item in file_entries),
        "files_count": len(file_entries),
        "licence": licence,
        "status": status,
        "source_url": source_url,
        "citation": citation,
        "notes": notes,
        "retrieved": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "files": file_entries,
    }
    entries = [old for old in entries if old.get("dataset") != dataset]
    entries.append(entry)
    manifest_path.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return entry


def record_failure(dataset: str, source_url: str, licence: str, citation: str, error: str) -> None:
    manifest_add(dataset, [], source_url, licence, citation, f"FETCH FAILURE: {error}")


def entry_file(path: Path, digest: str) -> dict:
    return {"path": path.resolve().relative_to(raw_root().resolve()).as_posix(),
            "bytes": path.stat().st_size, "sha256": digest}


def fetch_one(dataset: str, filename: str, url: str, *, expected_size: int | None = None,
              licence: str, citation: str, notes: str = "") -> dict:
    dest = raw_root() / dataset / filename
    digest = download(url, dest, expected_size)
    file_entry = entry_file(dest, digest)
    manifest_add(dataset, [file_entry], url, licence, citation, notes)
    return file_entry
