from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from urllib.parse import urlencode

from .common import manifest_add, raw_root, record_failure
from .net import get

DATASET = "rover_images"
LICENCE = "Raw images from NASA are not copyrighted (#55); retain each feed credit and check third-party assets."
CITATION = "NASA/JPL Raw Image Feed; key number #51; PDS PLACES localizations for rover positions (#52–53)."
BASE = "https://mars.nasa.gov/rss/api/"
ROVERS = {"perseverance": "mars2020", "curiosity": "msl"}


def main():
    try:
        all_files = []
        for rover, category in ROVERS.items():
            selected, page = [], 0
            total_results = None
            error_message = None
            while len(selected) < 300:
                params = {"feed": "raw_images", "category": category, "feedtype": "json",
                          "num": 100, "page": page, "order": "sol desc"}
                body = json.loads(get(BASE + "?" + urlencode(params)))
                images = body.get("images", [])
                total_results = body.get("total_results")
                error_message = body.get("error_message")
                for image in images:
                    camera = image.get("camera") or {}
                    instrument = str(camera.get("instrument") or camera.get("name") or "")
                    full = (image.get("image_files") or {}).get("full_res")
                    allowed = any(x in instrument.upper() for x in ("NAVCAM", "MCZ", "MASTCAM"))
                    if full and allowed and image.get("sample_type", "Full") == "Full":
                        selected.append({"url": full, "credit": image.get("credit"),
                                         "sol": image.get("sol"), "site": image.get("site"),
                                         "drive": image.get("drive"), "camera": instrument,
                                         "date": image.get("date_taken_utc") or image.get("date_taken_mars")
                                                 or image.get("date_taken") or image.get("utc") or image.get("date"),
                                         "imageid": image.get("imageid"), "caption": image.get("caption")})
                        if len(selected) >= 300:
                            break
                if not images or (total_results is not None and (page + 1) * 100 >= int(total_results)):
                    break
                page += 1
                time.sleep(1.05)
            # Keep requests at least one second apart across rover categories as well as pages.
            time.sleep(1.05)
            snapshot = {"rover": rover, "category": category,
                        "retrieved": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        "total_results": total_results, "error_message": error_message,
                        "count": min(300, len(selected)), "images": selected[:300]}
            dest = raw_root() / DATASET / f"{rover}_snapshot.json"
            dest.parent.mkdir(parents=True, exist_ok=True)
            payload = (json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n").encode()
            dest.write_bytes(payload)
            all_files.append({"path": dest.resolve().relative_to(raw_root().resolve()).as_posix(),
                              "bytes": len(payload), "sha256": __import__("hashlib").sha256(payload).hexdigest()})
        manifest_add(DATASET, all_files, BASE, LICENCE, CITATION,
                     "300 most recent full-frame Navcam/Mastcam images per rover where returned by feed. Metadata only; "
                     "zero MSL entries is preserved as an endpoint response rather than inferred as no historical images.",
                     status="partial failure" if any(json.loads((raw_root() / DATASET / f"{rover}_snapshot.json").read_text(encoding="utf-8")).get("error_message") for rover in ROVERS) else "downloaded")
    except Exception as exc:
        record_failure(DATASET, BASE, LICENCE, CITATION, str(exc))
        raise


if __name__ == "__main__":
    main()
