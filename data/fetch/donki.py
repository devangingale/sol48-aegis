from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.parse import urlencode

from .common import manifest_add, raw_root, record_failure
from .net import get

DATASET = "donki"
LICENCE = "NASA CCMC / DONKI data; cite NASA source."
CITATION = "NASA Community Coordinated Modeling Center, DONKI CME, FLR, SEP and GST endpoints; research R6 and audit-R6."
BASE = "https://api.nasa.gov/DONKI/"


def main():
    now = datetime.now(timezone.utc)
    start = (now - timedelta(days=90)).date().isoformat()
    end = now.date().isoformat()
    key = os.environ.get("NASA_API_KEY", "DEMO_KEY")
    files, failures = [], []
    for kind in ("CME", "FLR", "SEP", "GST"):
        url = BASE + kind + "?" + urlencode({"startDate": start, "endDate": end, "api_key": key})
        payload = None
        for attempt in range(4):
            try:
                payload = json.loads(get(url))
                break
            except HTTPError as exc:
                if exc.code not in (429, 503) or attempt == 3:
                    failures.append(f"{kind}: HTTP {exc.code} {exc.reason}")
                    break
                time.sleep(2 ** attempt)
            except Exception as exc:
                failures.append(f"{kind}: {type(exc).__name__}: {exc}")
                break
        if payload is not None:
            record = {"endpoint": kind, "startDate": start, "endDate": end,
                      "retrieved": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                      "events": payload}
            dest = raw_root() / DATASET / f"{kind.lower()}_{start}_{end}.json"
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode()
            dest.write_bytes(data)
            files.append({"path": dest.resolve().relative_to(raw_root().resolve()).as_posix(),
                          "bytes": len(data), "sha256": __import__("hashlib").sha256(data).hexdigest()})
    notes = f"90-day request window {start} through {end}; failures: " + ("; ".join(failures) if failures else "none")
    manifest_add(DATASET, files, BASE, LICENCE, CITATION, notes,
                 status="partial failure" if failures else "downloaded")
    if failures:
        print(notes)


if __name__ == "__main__":
    main()
