from __future__ import annotations

import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from data.fetch.common import download, manifest_add


PAYLOAD = (b"range-resume-payload-" * 8192) + b"end"


class RangeHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        start = 0
        header = self.headers.get("Range")
        if header:
            start = int(header.removeprefix("bytes=").removesuffix("-"))
        body = PAYLOAD[start:]
        self.send_response(206 if start else 200)
        if start:
            self.send_header("Content-Range", f"bytes {start}-{len(PAYLOAD)-1}/{len(PAYLOAD)}")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


def test_download_resumes_partial_file(tmp_path: Path):
    server = HTTPServer(("127.0.0.1", 0), RangeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        dest = tmp_path / "payload.bin"
        dest.with_name(dest.name + ".part").write_bytes(PAYLOAD[:1000])
        digest = download(f"http://127.0.0.1:{server.server_port}/payload", dest, len(PAYLOAD))
        assert dest.read_bytes() == PAYLOAD
        assert digest == hashlib.sha256(PAYLOAD).hexdigest()
        assert not dest.with_name(dest.name + ".part").exists()
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_manifest_add_is_idempotent(tmp_path: Path, monkeypatch):
    root = tmp_path / "raw-data"
    root.mkdir()
    manifest = root / "manifest.json"
    manifest.write_text("[]", encoding="utf-8")
    monkeypatch.setenv("AEGIS_ROOT", str(tmp_path))
    args = ("sample", [{"name": "one.dat", "bytes": 3, "sha256": "abc"}],
            "https://example.test/one.dat", "NASA PDS public domain", "Sample citation", "note")
    manifest_add(*args)
    manifest_add(*args)
    entries = json.loads(manifest.read_text(encoding="utf-8"))
    assert len(entries) == 1
    assert entries[0]["dataset"] == "sample"
    assert entries[0]["bytes_total"] == 3
    assert entries[0]["files_count"] == 1
